"""The Reviewer's AI check, through the shared LLM runner (llm/).

After the code checks pass, the model reads the plan as a person would and lists problems code
can't see (gear that doesn't fit the weather, a confusing order of hikes). It can only ADD
reasons to send the plan back: it never passes a plan the code sent back, never fixes the plan,
and never overrides a safety flag.

Guard (code): the answer must match the format, and every number in a problem must appear in
the plan (agents/safety/text_guard.py `parse_reviewer_problems`). Anything else is ignored and
the code result stands.

The AI is asked only in round 1. If its point can't be fixed, round 2 is code-only, so an AI
note can use at most one send-back and can never trap a plan in the loop.

Prompt: prompts/reviewer_check_v1.md. The model sees trail names, times, distances, gear and the
notes the user will see; never contacts, phone numbers or location.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, Protocol

from pydantic import BaseModel, Field

from agents.safety.text_guard import load_prompt, parse_reviewer_problems

from .reviewer import (
    HikePlanLike,
    Issue,
    ReservationLike,
    Review,
    SafetyResultLike,
    TrailFacts,
    review,
)

AGENT = "reviewer"  # llm/policy.py: Sonnet, no tools
PROMPT = "reviewer_check_v1"
CHECK_ID = "ai_review"
MAX_AI_ISSUES = 5


class RunnerLike(Protocol):
    def run(self, agent: str, user: str, *, system: str, **kwargs: Any) -> Any: ...


class Problem(BaseModel):
    what: str = Field(min_length=1, max_length=300)
    where: str = Field(max_length=120)


class ReviewerAnswer(BaseModel):
    problems: list[Problem] = Field(default_factory=list, max_length=10)


def _clock(t: Any) -> str:
    hour = t.hour % 12 or 12
    return f"{hour}:{t.minute:02d} {'am' if t.hour < 12 else 'pm'}"


def plan_text(plan: HikePlanLike) -> str:
    """The plan as the hiker would read it: one line per hike, then the day's gear."""
    lines = []
    for d in plan.days:
        for h in d.hikes:
            lines.append(
                f"{d.date:%a %b} {d.date.day}: {h.name}, {h.distance_miles:g} mi, "
                f"{h.elevation_gain_ft:g} ft climb, {_clock(h.start_time)} to "
                f"{_clock(h.expected_return)}."
            )
        gear = getattr(d, "gear", ())  # schema 2.2.0 HikeDay.gear
        if gear:
            lines.append(f"  Gear: {', '.join(gear)}.")
    return "\n".join(lines)


def user_message(plan: HikePlanLike, reservation: ReservationLike, notes: str) -> str:
    return (
        f"Plan for {reservation.arrival_date} to {reservation.departure_date}:\n"
        f"{plan_text(plan)}\n\n"
        f"Conditions and notes the hiker will see:\n{notes.strip() or 'none'}"
    )


def ai_issues(
    plan: HikePlanLike,
    reservation: ReservationLike,
    runner: RunnerLike,
    notes: str = "",
) -> tuple[Issue, ...]:
    """Problems from the model that passed the guard. Empty on any model problem."""
    user = user_message(plan, reservation, notes)
    try:
        result = runner.run(
            AGENT,
            user,
            system=load_prompt(PROMPT),
            schema=ReviewerAnswer,
            fallback=lambda: None,
        )
    except Exception:  # noqa: BLE001 - the code review stands
        return ()
    if result.used_fallback or result.parsed is None:
        return ()
    problems = parse_reviewer_problems(json.dumps(result.parsed.model_dump()), user)
    if not problems:
        return ()
    return tuple(
        Issue(CHECK_ID, f"{p['what']} ({p['where']})" if p["where"] else p["what"])
        for p in problems[:MAX_AI_ISSUES]
    )


def review_with_ai(
    plan: HikePlanLike,
    reservation: ReservationLike,
    safety: SafetyResultLike | None,
    trails: Mapping[str, TrailFacts],
    round: int = 1,
    *,
    runner: RunnerLike | None = None,
    notes: str | Sequence[str] = "",
) -> Review:
    """`review()`, plus the AI check when the code checks pass in round 1.

    `notes` is what the hiker will see next to the plan (conditions summary, safety warnings).
    """
    result = review(plan, reservation, safety, trails, round)
    if runner is None or result.verdict != "pass" or round != 1:
        return result
    text = notes if isinstance(notes, str) else "\n".join(notes)
    issues = ai_issues(plan, reservation, runner, text)
    if not issues:
        return result
    return Review("send_back", issues, round)
