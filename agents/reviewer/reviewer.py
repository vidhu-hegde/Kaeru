"""Reviewer: checks the whole plan one last time before the user sees it.

It finds problems and sends the plan back with reasons. It NEVER fixes the plan itself
(proposal: "sends work back; never fixes it itself"). The Orchestrator owns the loop: it sends
the plan back to the Planner at most 3 times, then shows the user what is still wrong
(`unresolved_summary`).

These are code checks: exact, repeatable and testable. An LLM check (for example, "does the
explanation match the numbers?") will be added once the shared runner in llm/ exists.

Inputs are read by field name, using the shared formats in schemas/ (HikePlan, Reservation,
SafetyResult), so the real Pydantic objects work directly.
"""

from __future__ import annotations

import csv
import itertools
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol

ROOT = Path(__file__).resolve().parents[2]
TRAILS_CSV = ROOT / "data" / "clean" / "trails.csv"

MAX_ROUNDS = 3  # proposal: the Reviewer can send a plan back up to 3 times
NUMBER_TOLERANCE = 0.02  # plan numbers must be within 2% of our trail data
DURATION_TOLERANCE_MIN = 5  # return - start must match est_duration_minutes
TOOL_SOURCE_PREFIX = "mcp:"  # hike numbers must come from an MCP tool, never an LLM

# Which park each campground is in (schemas/base.py CAMPGROUND_NAMES).
CAMPGROUND_PARK = {232447: "yose", 232449: "yose", 232508: "acad", 234674: "acad"}


# ---- Inputs (field names of the shared formats) ----------------------------------------
class ProvenanceLike(Protocol):
    source: str


class HikeLike(Protocol):
    trail_id: str
    name: str
    distance_miles: float
    elevation_gain_ft: float
    est_duration_minutes: int
    start_time: datetime
    expected_return: datetime
    provenance: ProvenanceLike


class HikeDayLike(Protocol):
    date: date
    hikes: Sequence[HikeLike]


class HikePlanLike(Protocol):
    trip_id: str
    days: Sequence[HikeDayLike]


class ReservationLike(Protocol):
    campground_id: int
    arrival_date: date
    departure_date: date

    @property
    def is_fully_confirmed(self) -> bool: ...


class SafetyResultLike(Protocol):
    plan_id: str
    status: str


@dataclass(frozen=True)
class TrailFacts:
    """What the Reviewer needs from data/clean/trails.csv."""

    trail_id: str
    name: str
    park_code: str
    distance_miles: float
    elevation_gain_ft: float
    overlaps_with: frozenset[str] = frozenset()


def load_trail_facts(path: Path = TRAILS_CSV) -> dict[str, TrailFacts]:
    with path.open(encoding="utf-8") as f:
        return {
            r["trail_id"]: TrailFacts(
                trail_id=r["trail_id"],
                name=r["name"],
                park_code=r["park_code"],
                distance_miles=float(r["distance_miles"]),
                elevation_gain_ft=float(r["elevation_gain_ft"]),
                overlaps_with=frozenset(t for t in r["overlaps_with"].split(";") if t),
            )
            for r in csv.DictReader(f)
        }


# ---- Output ----------------------------------------------------------------------------
@dataclass(frozen=True)
class Issue:
    check_id: str
    message: str  # plain words, for the Planner and, after 3 rounds, for the user
    day: date | None = None
    trail_id: str | None = None


@dataclass(frozen=True)
class Review:
    verdict: Literal["pass", "send_back"]
    issues: tuple[Issue, ...] = field(default_factory=tuple)
    round: int = 1

    @property
    def check_ids(self) -> list[str]:
        return sorted({i.check_id for i in self.issues})

    @property
    def rounds_left(self) -> int:
        return max(0, MAX_ROUNDS - self.round)

    def unresolved_summary(self) -> str:
        """What the user is shown when the plan still has problems after the last round."""
        if not self.issues:
            return "The plan passed every check."
        lines = [
            (
                f"We couldn't fix {len(self.issues)} problem(s) in your plan after "
                f"{self.round} tries. Please look at these before you go:"
            )
        ]
        lines += [f"- {i.message}" for i in self.issues]
        return "\n".join(lines)


# ---- Checks ----------------------------------------------------------------------------
def _close(a: float, b: float) -> bool:
    return abs(a - b) <= NUMBER_TOLERANCE * max(abs(b), 1.0)


def _check_ready(
    plan: HikePlanLike, reservation: ReservationLike, safety: SafetyResultLike | None
) -> list[Issue]:
    issues = []
    if not reservation.is_fully_confirmed:
        issues.append(
            Issue(
                "booking_not_confirmed",
                "The user hasn't confirmed every booking detail yet, so planning shouldn't "
                "have started.",
            )
        )
    if safety is None:
        issues.append(
            Issue("safety_missing", "The plan hasn't been through the safety check.")
        )
    elif safety.plan_id != plan.trip_id:
        issues.append(
            Issue(
                "safety_wrong_plan",
                f"The safety check is for plan {safety.plan_id}, not {plan.trip_id}.",
            )
        )
    elif safety.status != "pass":
        issues.append(
            Issue(
                "safety_flagged",
                "The safety check flagged this plan. The Planner must change it first.",
            )
        )
    return issues


def _check_days(plan: HikePlanLike, reservation: ReservationLike) -> list[Issue]:
    issues = []
    arrive, leave = reservation.arrival_date, reservation.departure_date
    seen: set[date] = set()
    for d in plan.days:
        if d.date in seen:
            issues.append(
                Issue("duplicate_day", f"{d.date} appears twice in the plan.", d.date)
            )
        seen.add(d.date)
        if not arrive <= d.date <= leave:
            issues.append(
                Issue(
                    "day_outside_stay",
                    f"{d.date} is outside the stay ({arrive} to {leave}).",
                    d.date,
                )
            )
    full_day = arrive + timedelta(days=1)
    while full_day < leave:
        if full_day not in seen:
            issues.append(
                Issue(
                    "missing_day",
                    f"{full_day} is a full day at the park but has no hikes planned.",
                    full_day,
                )
            )
        full_day += timedelta(days=1)
    if not plan.days:
        issues.append(Issue("empty_plan", "The plan has no hikes."))
    return issues


def _check_hikes(
    plan: HikePlanLike,
    reservation: ReservationLike,
    trails: Mapping[str, TrailFacts],
) -> list[Issue]:
    issues = []
    park = CAMPGROUND_PARK.get(reservation.campground_id)
    used_on: dict[str, date] = {}
    for d in plan.days:
        for h in d.hikes:
            t = trails.get(h.trail_id)
            if t is None:
                issues.append(
                    Issue(
                        "unknown_trail",
                        f"{h.trail_id} is not one of our trails.",
                        d.date,
                        h.trail_id,
                    )
                )
                continue
            if park and t.park_code != park:
                issues.append(
                    Issue(
                        "wrong_park",
                        f"{t.name} is in a different park from the campsite.",
                        d.date,
                        h.trail_id,
                    )
                )
            if not (
                _close(h.distance_miles, t.distance_miles)
                and _close(h.elevation_gain_ft, t.elevation_gain_ft)
            ):
                issues.append(
                    Issue(
                        "numbers_dont_match",
                        f"{t.name}: the plan says {h.distance_miles} mi and "
                        f"{h.elevation_gain_ft:.0f} ft, but our trail data says "
                        f"{t.distance_miles} mi and {t.elevation_gain_ft:.0f} ft.",
                        d.date,
                        h.trail_id,
                    )
                )
            if not h.provenance.source.startswith(TOOL_SOURCE_PREFIX):
                issues.append(
                    Issue(
                        "numbers_not_from_tool",
                        f"{t.name}: the hike numbers say they came from "
                        f"'{h.provenance.source}', not from a math tool.",
                        d.date,
                        h.trail_id,
                    )
                )
            if h.start_time.date() != d.date:
                issues.append(
                    Issue(
                        "wrong_date",
                        f"{t.name} is listed on {d.date} but starts on "
                        f"{h.start_time.date()}.",
                        d.date,
                        h.trail_id,
                    )
                )
            planned = (h.expected_return - h.start_time).total_seconds() / 60
            if abs(planned - h.est_duration_minutes) > DURATION_TOLERANCE_MIN:
                issues.append(
                    Issue(
                        "times_dont_add_up",
                        f"{t.name}: start to return is {planned:.0f} minutes, but the hike "
                        f"time is {h.est_duration_minutes} minutes.",
                        d.date,
                        h.trail_id,
                    )
                )
            if h.trail_id in used_on:
                issues.append(
                    Issue(
                        "repeated_trail",
                        f"{t.name} is planned twice ({used_on[h.trail_id]} and {d.date}).",
                        d.date,
                        h.trail_id,
                    )
                )
            used_on.setdefault(h.trail_id, d.date)
        issues += _check_same_day(d, trails)
    return issues


def _check_same_day(d: HikeDayLike, trails: Mapping[str, TrailFacts]) -> list[Issue]:
    issues = []
    hikes = sorted(d.hikes, key=lambda h: h.start_time)
    for before, after in itertools.pairwise(hikes):
        if after.start_time < before.expected_return:
            issues.append(
                Issue(
                    "hikes_overlap",
                    f"On {d.date}, {after.name} starts before {before.name} is finished.",
                    d.date,
                    after.trail_id,
                )
            )
    ids = [h.trail_id for h in hikes]
    for i, a in enumerate(ids):
        for b in ids[i + 1 :]:
            if a in trails and b in trails[a].overlaps_with:
                issues.append(
                    Issue(
                        "same_path_twice",
                        f"On {d.date}, {trails[a].name} and {trails[b].name} share most of "
                        f"the same path.",
                        d.date,
                        b,
                    )
                )
    return issues


def review(
    plan: HikePlanLike,
    reservation: ReservationLike,
    safety: SafetyResultLike | None,
    trails: Mapping[str, TrailFacts],
    round: int = 1,
) -> Review:
    """Check the full plan. Never changes it; returns pass, or send_back with reasons."""
    if round < 1:
        raise ValueError("round starts at 1")
    issues = (
        _check_ready(plan, reservation, safety)
        + _check_days(plan, reservation)
        + _check_hikes(plan, reservation, trails)
    )
    return Review("send_back" if issues else "pass", tuple(issues), round)
