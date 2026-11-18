"""The Reviewer's AI check, through the shared LLM runner (llm/).

After the code checks pass, the model reads the plan as a person would and lists problems code
can't see (gear that doesn't fit the weather, a confusing order of hikes). Its points become
NOTES shown beside the plan (`Review.notes`). They never send the plan back: the Planner's gear
and times come from code, so it couldn't act on them, and the Orchestrator's loop guard would
stop the trip as "no progress" (Francesca and Vidhatri, #51). The AI never passes a plan the
code sent back, never fixes the plan and never overrides a safety flag.

Guard (code): the answer must match the format, every number in a point must appear in the plan
(`parse_reviewer_problems`), and each point must pass `check_text` (no links, no made-up times,
no "someone was contacted"). Anything else is dropped and the code result stands.

Prompt: prompts/reviewer_check_v1.md. The model sees trail names, times, distances, gear and the
notes the user will see; never contacts, phone numbers or location.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, Protocol

from pydantic import BaseModel, Field

from agents.safety.text_guard import check_text, load_prompt, parse_reviewer_problems

from .reviewer import (
    HikePlanLike,
    ReservationLike,
    Review,
    SafetyResultLike,
    TrailFacts,
    review,
)

AGENT = "reviewer"  # llm/policy.py: Sonnet, no tools
PROMPT = "reviewer_check_v1"
MAX_AI_NOTES = 5
MAX_NOTE_CHARS = 300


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


def ai_notes(
    plan: HikePlanLike,
    reservation: ReservationLike,
    runner: RunnerLike,
    notes: str = "",
) -> tuple[str, ...]:
    """Points from the model that passed the guard. Empty on any model problem."""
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
    out = []
    for p in problems:
        note = f"{p['what']} ({p['where']})" if p["where"] else p["what"]
        if check_text(note, user, max_chars=MAX_NOTE_CHARS).ok:
            out.append(note)
    return tuple(out[:MAX_AI_NOTES])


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
    """`review()`, plus the AI's points as notes when the code checks pass.

    The verdict always comes from the code checks. `notes` is what the hiker will see next to
    the plan (conditions summary, safety warnings), so the AI doesn't repeat it.
    """
    result = review(plan, reservation, safety, trails, round)
    if runner is None or result.verdict != "pass":
        return result
    text = notes if isinstance(notes, str) else "\n".join(notes)
    found = ai_notes(plan, reservation, runner, text)
    return replace(result, notes=found) if found else result
