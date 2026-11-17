"""Reviewer: checks the whole plan one last time before the user sees it.

It finds problems and sends the plan back with reasons. It NEVER fixes the plan itself
(proposal: "sends work back; never fixes it itself"). The Orchestrator owns the loop: it sends
the plan back to the Planner at most 3 times, then shows the user what is still wrong
(`unresolved_summary`).

These are code checks: exact, repeatable and testable. The optional LLM check (problems code
can't see, e.g. gear that doesn't fit the weather) is in ai_check.py: `review_with_ai` runs
these checks first; the AI's points become `Review.notes` beside the plan and never send it
back.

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

MAX_ROUNDS = 3  # proposal: the Reviewer can send a plan back up to 3 times (rounds 1-3)
NUMBER_TOLERANCE = 0.02  # plan numbers must be within 2% of our trail data
DURATION_TOLERANCE_MIN = 5  # return - start must match est_duration_minutes
TOOL_SOURCE_PREFIX = "mcp:"  # hike numbers must come from an MCP tool, never an LLM

# Which park each campground is in (schemas/base.py CAMPGROUND_NAMES has the names but not
# the park; move this there if the shared formats add it).
CAMPGROUND_PARK = {232447: "yose", 232449: "yose", 232508: "acad", 234674: "acad"}

# Problems the Planner can't fix by changing hikes. They go straight to the user instead of
# using up review rounds (Orchestrator review on #9 and #13).
NOT_FIXABLE = frozenset({"booking_not_confirmed", "data_out_of_date"})
# Safety rules the Planner can't fix (agents/safety/rules.py NOT_FIXABLE).
SAFETY_NOT_FIXABLE = frozenset({"data_fresh"})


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
    revision: int  # schema 2.0.0: 1 for the first plan, +1 each time it is revised
    days: Sequence[HikeDayLike]


class ReservationLike(Protocol):
    campground_id: int
    arrival_date: date
    departure_date: date

    @property
    def is_fully_confirmed(self) -> bool: ...


class RuleResultLike(Protocol):
    rule_id: str
    passed: bool


class SafetyResultLike(Protocol):
    trip_id: str
    plan_revision: int  # which HikePlan.revision the safety check ran on
    status: str
    rule_results: Sequence[RuleResultLike]


@dataclass(frozen=True)
class TrailFacts:
    """What the Reviewer needs from data/clean/trails.csv."""

    trail_id: str
    name: str
    park_code: str
    distance_miles: float
    elevation_gain_ft: float
    overlaps_with: frozenset[str] = frozenset()
    # Some trails need an extra walk to the trailhead in some months (e.g. Grizzly Giant has
    # no shuttle in winter: +4 mi, +500 ft). The hike-time tool includes it in those months.
    access_extra_months: frozenset[int] = frozenset()
    access_extra_miles: float = 0.0
    access_extra_gain_ft: float = 0.0

    def miles_and_gain(self, month: int) -> tuple[float, float]:
        """The numbers a correct plan should show for a hike in this month."""
        if month in self.access_extra_months:
            return (
                self.distance_miles + self.access_extra_miles,
                self.elevation_gain_ft + self.access_extra_gain_ft,
            )
        return self.distance_miles, self.elevation_gain_ft


def _months(text: str) -> frozenset[int]:
    return frozenset(int(m) for m in text.split(";") if m.strip())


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
                access_extra_months=_months(r.get("access_extra_months", "")),
                access_extra_miles=float(r.get("access_extra_miles") or 0),
                access_extra_gain_ft=float(r.get("access_extra_gain_ft") or 0),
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
    # Points from the AI check (ai_check.py), shown beside the plan. Never change the verdict.
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def check_ids(self) -> list[str]:
        return sorted({i.check_id for i in self.issues})

    @property
    def rounds_left(self) -> int:
        """Send-backs still allowed after this one (rounds 1-3 may send back)."""
        return max(0, MAX_ROUNDS - self.round)

    @property
    def planner_can_fix(self) -> bool:
        """False if any problem needs the user, not the Planner (e.g. data out of date)."""
        return not any(i.check_id in NOT_FIXABLE for i in self.issues)

    @property
    def shared_verdict(self) -> Literal["approved", "send_back", "escalate"]:
        """The verdict in the shared ReviewResult format (schema 2.0.0).

        approved: no problems. send_back: rounds 1-3, and the Planner can fix it.
        escalate: the 4th review still has problems, or the Planner can't fix them.
        """
        if self.verdict == "pass":
            return "approved"
        if self.round > MAX_ROUNDS or not self.planner_can_fix:
            return "escalate"
        return "send_back"

    def unresolved_summary(self) -> str:
        """What the user is shown when the plan still has problems after the last round."""
        if not self.issues:
            return "The plan passed every check."
        if self.planner_can_fix:
            intro = (
                f"We couldn't fix {len(self.issues)} problem(s) in your plan after "
                f"{MAX_ROUNDS} rounds of changes. Please look at these before you go:"
            )
        else:
            intro = "Your plan needs your attention before we can finish it:"
        return "\n".join([intro] + [f"- {i.message}" for i in self.issues])

    def contract_fields(
        self, trip_id: str, plan_revision: int, now: datetime
    ) -> dict[str, object]:
        """Fields for the shared ReviewResult: `ReviewResult(**review.contract_fields(...))`."""
        verdict = self.shared_verdict
        if verdict == "approved":
            reason = None
        elif verdict == "escalate":
            reason = self.unresolved_summary()
        else:
            reason = " ".join(i.message for i in self.issues)
        return {
            "trip_id": trip_id,
            "plan_revision": plan_revision,
            "verdict": verdict,
            "reason": reason,
            "round_number": self.round,
            "provenance": {"source": "reviewer code checks", "fetched_at": now},
        }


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
    elif safety.trip_id != plan.trip_id:
        issues.append(
            Issue(
                "safety_wrong_plan",
                f"The safety check is for trip {safety.trip_id}, not {plan.trip_id}.",
            )
        )
    elif safety.plan_revision != plan.revision:
        issues.append(
            Issue(
                "safety_old_revision",
                f"The safety check ran on version {safety.plan_revision} of the plan, but this "
                f"is version {plan.revision}. Check the latest version.",
            )
        )
    elif safety.status != "pass":
        failed = {r.rule_id for r in safety.rule_results if not r.passed}
        if failed and failed <= SAFETY_NOT_FIXABLE:
            issues.append(
                Issue(
                    "data_out_of_date",
                    "The weather data may be out of date, or there's no forecast yet for "
                    "these dates. We'll check the plan again closer to the trip.",
                )
            )
        else:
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
            want_miles, want_gain = t.miles_and_gain(d.date.month)
            if not (
                _close(h.distance_miles, want_miles)
                and _close(h.elevation_gain_ft, want_gain)
            ):
                issues.append(
                    Issue(
                        "numbers_dont_match",
                        f"{t.name}: the plan says {h.distance_miles} mi and "
                        f"{h.elevation_gain_ft:.0f} ft, but our trail data says "
                        f"{want_miles:g} mi and {want_gain:.0f} ft.",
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
