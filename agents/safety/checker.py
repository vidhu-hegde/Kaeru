"""Safety Checker: runs every rule on every hike of a plan. Code decides pass or flag."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Protocol

from . import rules
from .rules import ConditionsLike, HikeLike, Profile, RuleResult
from .trails import Trail


class HikeDayLike(Protocol):
    date: date
    hikes: Sequence[HikeLike]


@dataclass(frozen=True)
class SafetyCheck:
    status: Literal["pass", "flag"]
    rule_results: tuple[RuleResult, ...]

    @property
    def flags(self) -> list[str]:
        """The rule IDs that failed, sorted, each listed once."""
        return sorted({r.rule_id for r in self.rule_results if not r.passed})

    @property
    def failed(self) -> list[RuleResult]:
        return [r for r in self.rule_results if not r.passed]

    @property
    def warnings(self) -> list[RuleResult]:
        """Passing results that still carry a note for the user (e.g. icy footing)."""
        return [r for r in self.rule_results if r.passed and "warning" in r.values]

    @property
    def planner_can_fix(self) -> bool:
        """False when a flag can't be fixed by changing hikes (e.g. no forecast yet).

        The Orchestrator then tells the user "data may be out of date" instead of sending the
        plan back to the Planner and using up review rounds (review on #9).
        """
        return not any(r.rule_id in rules.NOT_FIXABLE for r in self.failed)

    def contract_fields(
        self,
        trip_id: str,
        plan_revision: int,
        explanation: str | None,
        checked_at: datetime,
    ) -> dict[str, object]:
        """Fields for the shared SafetyResult format (schema 2.0.0):
        `SafetyResult(**check.contract_fields(plan.trip_id, plan.revision, text, now))`.

        `plan_revision` says which HikePlan.revision was checked, so the Reviewer can tell a
        result for an older version of the plan. Kept as a plain dict so this module doesn't
        depend on schemas/ before it is merged.
        """
        return {
            "trip_id": trip_id,
            "plan_revision": plan_revision,
            "status": self.status,
            "rule_results": [
                {"rule_id": r.rule_id, "passed": r.passed, "values": dict(r.values)}
                for r in self.rule_results
            ],
            "explanation": explanation,
            "provenance": {"source": "safety rules", "fetched_at": checked_at},
        }


def _tag(result: RuleResult, day: date, trail_id: str | None = None) -> RuleResult:
    """Add which day (and hike) a result is about, so the explanation can say so."""
    extra = {"date": day.isoformat()}
    if trail_id:
        extra["trail_id"] = trail_id
    return RuleResult(result.rule_id, result.passed, {**extra, **result.values})


def check_plan(
    days: Sequence[HikeDayLike],
    conditions: Mapping[date, ConditionsLike],
    profile: Profile,
    trails: Mapping[str, Trail],
    checked_at: datetime,
) -> SafetyCheck:
    """Check a whole plan. `conditions` holds one Conditions per hike date.

    A day with no Conditions is flagged by `data_fresh` and its weather rules are skipped:
    we never treat missing data as safe (CLAUDE.md). An unknown trail_id is an error, not a
    pass, because the Planner may only use our curated trails.
    """
    results: list[RuleResult] = []
    for day in days:
        d = day.date
        unknown = [h.trail_id for h in day.hikes if h.trail_id not in trails]
        if unknown:
            raise ValueError(f"unknown trail_id(s) on {d}: {unknown}")
        day_trails = [trails[h.trail_id] for h in day.hikes]
        c = conditions.get(d)

        if c is None:
            results.append(
                RuleResult(
                    "data_fresh",
                    False,
                    {"date": d.isoformat(), "missing": "conditions"},
                )
            )
        else:
            results.append(_tag(rules.data_fresh(c, d, checked_at), d))
        results.append(_tag(rules.fitness_per_day(day_trails, d, profile), d))

        for hike, trail in zip(day.hikes, day_trails, strict=True):
            per_hike = [
                rules.fitness_per_hike(trail, d, profile),
                rules.season(trail, d),
                rules.icy(trail, d, profile),
                rules.altitude(trail, profile),
                rules.tide(trail, hike),
            ]
            if c is not None:
                per_hike += [
                    rules.daylight_buffer(hike, c),
                    rules.storm_window(trail, c, hike),
                    rules.technical_trail(trail, c, profile),
                    rules.closure(hike, d, c),
                    rules.heat(hike, c),
                    rules.wind(trail, c, hike),
                ]
            results += [_tag(r, d, hike.trail_id) for r in per_hike]

    status: Literal["pass", "flag"] = (
        "pass" if all(r.passed for r in results) else "flag"
    )
    return SafetyCheck(status, tuple(results))
