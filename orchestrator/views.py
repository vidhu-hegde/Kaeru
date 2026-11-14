"""Scoped views: each agent sees only what its job needs (CLAUDE.md: context management).

Example: the Notifier's LLM sees the opening and the watch nickname, never the user's contacts,
fitness or location. These small models ARE the agent's whole context, so what is not a field
here can never leak into a prompt. `tests/vidhatri/test_views.py` fails if a forbidden field
(contacts, phone numbers, coordinates, fitness for the Notifier...) is ever added.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from pydantic import Field

from schemas import (
    Conditions,
    HikePlan,
    Opening,
    Reservation,
    SafetyResult,
    UserProfile,
    Watch,
)
from schemas.base import CAMPGROUND_NAMES, NonEmptyStr, Part

from .models import PARK_OF


class NotifierView(Part):
    """Everything the Notifier needs to word one campsite alert."""

    opening_id: NonEmptyStr
    campground_name: NonEmptyStr
    site_name: NonEmptyStr
    start_date: date
    end_date: date
    nights: int
    watch_nickname: NonEmptyStr  # the ONLY watch detail the Notifier's LLM may see


class ReaderView(Part):
    """The Confirmation Reader sees the email text and nothing about the user."""

    email_text: (
        str  # UNTRUSTED: wrapped with llm.untrusted() before it reaches a prompt
    )


class PlannerView(Part):
    """The Planner sees the booking, the fitness numbers and the conditions: no contacts."""

    trip_id: NonEmptyStr
    revision: int
    campground_id: int
    park_code: str
    campground_name: NonEmptyStr
    arrival_date: date
    departure_date: date
    fitness_level: str
    experience: str
    recent_longest_miles: float | None
    recent_climb_ft: float | None
    conditions: tuple[Conditions, ...]
    feedback: tuple[str, ...] = ()


class SafetyExplainerView(Part):
    """The Safety explainer sees the rule results it must put into plain words, nothing else."""

    trip_id: NonEmptyStr
    plan_revision: int
    failed_rules: tuple[str, ...]
    rule_values: dict[str, dict[str, Any]] = Field(default_factory=dict)


class ReviewerView(Part):
    """The Reviewer sees the plan, the stay dates and the safety result."""

    trip_id: NonEmptyStr
    plan: HikePlan
    arrival_date: date
    departure_date: date
    safety_status: str


def notifier_view(opening: Opening, watch: Watch) -> NotifierView:
    return NotifierView(
        opening_id=opening.opening_id,
        campground_name=CAMPGROUND_NAMES[opening.campground_id],
        site_name=opening.site_name,
        start_date=opening.start_date,
        end_date=opening.end_date,
        nights=opening.nights,
        watch_nickname=watch.nickname,
    )


def reader_view(email_text: str) -> ReaderView:
    return ReaderView(email_text=email_text)


def planner_view(
    trip_id: str,
    revision: int,
    reservation: Reservation,
    profile: UserProfile,
    conditions: tuple[Conditions, ...],
    feedback: tuple[str, ...] = (),
) -> PlannerView:
    return PlannerView(
        trip_id=trip_id,
        revision=revision,
        campground_id=reservation.campground_id,
        park_code=PARK_OF[reservation.campground_id],
        campground_name=CAMPGROUND_NAMES[reservation.campground_id],
        arrival_date=reservation.arrival_date,
        departure_date=reservation.departure_date,
        fitness_level=profile.fitness_level,
        experience=profile.experience,
        recent_longest_miles=profile.recent_longest_miles,
        recent_climb_ft=profile.recent_climb_ft,
        conditions=conditions,
        feedback=feedback,
    )


def safety_explainer_view(result: SafetyResult) -> SafetyExplainerView:
    failed = tuple(r.rule_id for r in result.rule_results if not r.passed)
    return SafetyExplainerView(
        trip_id=result.trip_id,
        plan_revision=result.plan_revision,
        failed_rules=failed,
        rule_values={
            r.rule_id: dict(r.values) for r in result.rule_results if not r.passed
        },
    )


def reviewer_view(
    plan: HikePlan, reservation: Reservation, safety: SafetyResult
) -> ReviewerView:
    return ReviewerView(
        trip_id=plan.trip_id,
        plan=plan,
        arrival_date=reservation.arrival_date,
        departure_date=reservation.departure_date,
        safety_status=safety.status,
    )


def estimate_tokens(view: Part) -> int:
    """A rough token count for a view (about 4 characters per token), for the context report
    when no real model usage is available (for example with stub agents)."""
    return max(1, len(json.dumps(view.model_dump(mode="json"), default=str)) // 4)
