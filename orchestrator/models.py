"""Orchestrator-local models: things that are NOT shared formats (yet).

Shared formats live in `schemas/` (Francesca). These small models are used only between the
Orchestrator and the agents until the team decides to promote them to shared formats:
  - Profile / Contact: the user's profile (Intake open question O6 / Safety request D4)
  - (the Confirmation Reader's result is the shared ConfirmationResult in schemas/)
    that `Reservation` cannot express (it requires all six fields)
  - IntakeResult, PendingConfirmation, Escalation

All are frozen and reject unknown fields, like the shared formats.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import AwareDatetime, Field

from schemas import Watch
from schemas.base import NonEmptyStr, Part

from .status import TripStatus

# Which park each campground is in (schemas/base.py CAMPGROUND_NAMES; trails.csv park_code).
PARK_OF: dict[int, str] = {
    232447: "yose",
    232449: "yose",
    232508: "acad",
    234674: "acad",
}

FitnessLevel = Literal["beginner", "moderate", "good", "very_good"]
Experience = Literal["rarely", "few_per_year", "monthly", "weekly"]


class Contact(Part):
    """An emergency contact. Only an ID: phone numbers are looked up at send time."""

    contact_ref: NonEmptyStr
    name: NonEmptyStr


class Profile(Part):
    user_ref: NonEmptyStr
    display_name: NonEmptyStr
    fitness_level: FitnessLevel
    experience: Experience
    recent_longest_miles: float | None = None
    recent_climb_ft: float | None = None
    contacts: tuple[Contact, ...] = Field(default=(), max_length=2)


class IntakeResult(Part):
    reply: str  # what to say to the user next
    complete: bool  # profile and watch/booking are finished
    profile: Profile | None = None
    watch: Watch | None = None
    has_booking: bool = False


class PendingConfirmation(Part):
    """What the human-approval step shows the user: each field and where it came from."""

    trip_id: NonEmptyStr
    fields: dict[str, Any]
    source_text: dict[str, str] = Field(default_factory=dict)
    unconfirmed: tuple[str, ...]
    missing: tuple[
        str, ...
    ] = ()  # fields the Reader did not find: the user fills these in


class Escalation(Part):
    """The app stopped and needs the user (CLAUDE.md: 'Escalate to the user')."""

    reason: str  # an EscalationReason value
    message: NonEmptyStr  # plain words, shown to the user
    details: dict[str, str] = Field(default_factory=dict)
    resume_to: tuple[TripStatus, ...]  # where the trip may go after the user decides
    created_at: AwareDatetime
