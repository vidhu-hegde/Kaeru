"""Planner fitness test: 20 hikers x 4 trips. What share of planned hikes fit each hiker?

    python -m eval.planner_profiles.run

Proposal target: at least 90% of hikes within the hiker's fitness band.

The real Trip Planner plans each of the 20 profiles in `profiles.json` on 4 trips (both parks,
winter, summer and autumn): 80 plans. Then every hike is checked against the hiker's band.

**The check does not use the Planner's or Safety's code.** The Planner chooses hikes with
Safety's own fitness rules, so asking those rules again would always say yes. Here the band
is worked out from the numbers written in `agents/safety/RULES.md` (`fitness_per_hike`), and
each hike's difficulty from the raw `trails.csv` columns (miles, climb, and the extra winter
walk to some trailheads), with the NPS Shenandoah formula. `profiles.json` also gives the band
worked out by hand, and the test checks the code gives the same.

**Weather is typical, not a forecast.** Real forecasts for these dates don't exist yet, so each
day gets the park's typical weather for that month (NOAA 1991-2020 normals, `tools.climate`)
and real sunrise and sunset (`sun_times`). `Conditions` has no "typical" mode, so these are
marked `forecast_available` (the source says "typical, not a forecast"). The share of days
with rain stands in for the chance of rain, and the wind is set calm (normals have no wind),
so the storm and wind rules are not what this measures: fitness is.
"""

from __future__ import annotations

import calendar
import csv
import json
import statistics
import sys
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from math import inf, sqrt
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PROFILES_JSON = HERE / "profiles.json"
TRAILS_CSV = ROOT / "data" / "clean" / "trails.csv"
TARGET = 0.90  # proposal: at least 90% of hikes within the band
MIN_HIKES, MAX_HIKES = 2, 3

# ---- the band, from RULES.md `fitness_per_hike` (written out again, not imported) -------
# "Steps: 50 -> 100 -> 150 -> 200 -> no limit"
LADDER = (50.0, 100.0, 150.0, 200.0, inf)
# Step 1, the fitness level: beginner 50, moderate 100, good 150, very good no limit.
START = {"beginner": 0, "moderate": 1, "good": 2, "very_good": 4}
TOP_FOR_OTHERS = 3  # only very_good starts at no limit; nobody else can reach it


def band(
    fitness: str, experience: str, miles: float | None, climb: float | None
) -> float:
    """The most difficult single hike this hiker should get (inf = no limit)."""
    step = START[fitness]
    # Step 2: "rarely or never" moves down one step (beginners stay at 50).
    if experience == "rarely":
        step = max(0, step - 1)
    # Step 3: a recent hike harder than the band moves up one step, never more.
    if (
        miles
        and climb
        and step < len(LADDER) - 1
        and shenandoah(miles, climb) > LADDER[step]
    ):
        step = min(TOP_FOR_OTHERS, step + 1)
    return LADDER[step]


def day_band(hike_band: float) -> float:
    """A day may be one step harder than a single hike; 200 stays 200 (`fitness_per_day`)."""
    if hike_band == inf:
        return inf
    i = LADDER.index(hike_band)
    return LADDER[min(TOP_FOR_OTHERS, i + 1)]


def shenandoah(miles: float, climb_ft: float) -> float:
    """NPS Shenandoah difficulty: sqrt(2 x climb x miles)."""
    return sqrt(2 * climb_ft * miles)


def trail_rows(path: Path = TRAILS_CSV) -> dict[str, dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as f:
        return {r["trail_id"]: r for r in csv.DictReader(f)}


def miles_and_climb(row: dict[str, str], month: int) -> tuple[float, float]:
    """The hike's miles and climb that month: plus the extra walk to the trailhead in the
    months it applies (e.g. Grizzly Giant in winter, no shuttle)."""
    miles, climb = float(row["distance_miles"]), float(row["elevation_gain_ft"])
    extra = {int(m) for m in row["access_extra_months"].split(";") if m.strip()}
    if month in extra:
        miles += float(row["access_extra_miles"] or 0)
        climb += float(row["access_extra_gain_ft"] or 0)
    return miles, climb


# ---- results ---------------------------------------------------------------------------------
@dataclass
class ProfileResult:
    profile_id: str
    band: float
    plans: int = 0
    no_plan: list[str] = field(default_factory=list)  # trip ids with no plan
    hikes: int = 0
    fit: int = 0
    too_hard: list[str] = field(default_factory=list)  # "trip: trail (score > band)"
    days: int = 0
    days_two_to_three: int = 0
    days_over: list[str] = field(default_factory=list)  # whole day above the day limit
    # Each hike's score divided by the band (only hikers with a limit).
    closeness: list[float] = field(default_factory=list)

    @property
    def share(self) -> float:
        return self.fit / self.hikes if self.hikes else 0.0


@dataclass
class Report:
    profiles: list[ProfileResult]
    trips: int

    @property
    def hikes(self) -> int:
        return sum(p.hikes for p in self.profiles)

    @property
    def fit(self) -> int:
        return sum(p.fit for p in self.profiles)

    @property
    def share(self) -> float:
        return self.fit / self.hikes if self.hikes else 0.0

    @property
    def plans(self) -> int:
        return sum(p.plans for p in self.profiles)

    @property
    def no_plan(self) -> list[str]:
        return [f"{p.profile_id} {t}" for p in self.profiles for t in p.no_plan]

    @property
    def too_hard(self) -> list[str]:
        return [f"{p.profile_id} {h}" for p in self.profiles for h in p.too_hard]

    @property
    def days_over(self) -> list[str]:
        return [f"{p.profile_id} {d}" for p in self.profiles for d in p.days_over]

    @property
    def passed(self) -> bool:
        return self.share >= TARGET and not self.no_plan and self.hikes > 0

    def summary(self) -> str:
        days = sum(p.days for p in self.profiles)
        full = sum(p.days_two_to_three for p in self.profiles)
        worst = min(self.profiles, key=lambda p: p.share)
        return (
            f"{self.fit} of {self.hikes} hikes within the band ({self.share:.0%}); "
            f"lowest profile {worst.profile_id} {worst.share:.0%}; "
            f"{self.plans} of {len(self.profiles) * self.trips} plans; "
            f"{full} of {days} days with 2-3 hikes (typical weather, not a forecast)"
        )


# ---- running the Planner -------------------------------------------------------------------
def load() -> dict[str, Any]:
    return json.loads(PROFILES_JSON.read_text(encoding="utf-8"))


def typical_conditions(park: str, day: date, now: datetime) -> Any:
    """That day's Conditions from the park's typical weather for the month (not a forecast)."""
    from schemas import Conditions
    from schemas.base import Provenance
    from tools import call_tool
    from tools.climate import typical_weather

    t = typical_weather(park, day.month)
    sun = call_tool("sun_times", {"park_code": park, "date": day.isoformat()})
    days_in_month = calendar.monthrange(day.year, day.month)[1]
    wet_share = round(100 * t.avg_wet_days / days_in_month)
    typical = Provenance(
        source=f"typical weather for the month, not a forecast ({t.provenance.source})",
        fetched_at=now,
    )
    sun_prov = Provenance(**sun["provenance"]) if "provenance" in sun else typical
    calm = Provenance(
        source="not in the climate normals: set calm for this test", fetched_at=now
    )
    return Conditions(
        park_code=park,  # type: ignore[arg-type]
        date=day,
        forecast_available=True,
        temp_high_f=t.avg_high_f,
        temp_low_f=t.avg_low_f,
        precip_chance_pct=wet_share,
        wind_mph=5.0,
        sunrise=datetime.fromisoformat(sun["sunrise"]),
        sunset=datetime.fromisoformat(sun["sunset"]),
        daylight_minutes=int(sun["daylight_minutes"]),
        field_provenance={
            "temp_high_f": typical,
            "temp_low_f": typical,
            "precip_chance_pct": typical,
            "wind_mph": calm,
            "nws_alerts": typical,
            "sunrise": sun_prov,
            "sunset": sun_prov,
            "daylight_minutes": sun_prov,
        },
        provenance=typical,
    )


def plan_one(profile: dict[str, Any], trip: dict[str, Any]) -> Any:
    """The real Planner's plan for this hiker on this trip, or None if it can't make one."""
    from agents.planner import NoSafeHikes, TripPlanner
    from orchestrator import fakes
    from orchestrator.agents import PlannerRequest

    arrival = date.fromisoformat(trip["arrival"])
    departure = date.fromisoformat(trip["departure"])
    now = datetime.combine(arrival - timedelta(days=1), time(12), UTC)
    days = [arrival + timedelta(days=i) for i in range((departure - arrival).days + 1)]
    user = fakes.make_profile(
        fitness=profile["fitness"], experience=profile["experience"]
    ).model_copy(
        update={
            "recent_longest_miles": profile["miles"],
            "recent_climb_ft": profile["climb"],
        }
    )
    reservation = fakes.make_reservation(
        arrival=arrival, departure=departure
    ).model_copy(update={"campground_id": trip["campground_id"]})
    request = PlannerRequest(
        trip_id=f"{profile['id']}-{trip['id']}",
        revision=1,
        reservation=reservation,
        profile=user,
        conditions=tuple(typical_conditions(trip["park"], d, now) for d in days),
        feedback=(),
    )
    try:
        return TripPlanner(clock=lambda: now).plan(request)
    except NoSafeHikes:
        return None


def score_plan(
    result: ProfileResult, trip_id: str, plan: Any, trails: dict[str, dict[str, str]]
) -> None:
    """Add one plan's hikes and days to the profile's result."""
    limit_day = day_band(result.band)
    for day in plan.days:
        result.days += 1
        result.days_two_to_three += MIN_HIKES <= len(day.hikes) <= MAX_HIKES
        day_miles = day_climb = 0.0
        for hike in day.hikes:
            miles, climb = miles_and_climb(trails[hike.trail_id], day.date.month)
            day_miles, day_climb = day_miles + miles, day_climb + climb
            score = shenandoah(miles, climb)
            result.hikes += 1
            if score <= result.band:
                result.fit += 1
            else:
                result.too_hard.append(
                    f"{trip_id} {day.date}: {hike.trail_id} ({score:.0f} > {result.band:.0f})"
                )
            if result.band != inf:
                result.closeness.append(score / result.band)
        if day.hikes and shenandoah(day_miles, day_climb) > limit_day:
            result.days_over.append(
                f"{trip_id} {day.date}: day {shenandoah(day_miles, day_climb):.0f} > "
                f"{limit_day:.0f}"
            )


def run(data: dict[str, Any] | None = None, planner=plan_one) -> Report:
    """Plan every profile on every trip and score the hikes. `planner` is swappable for tests."""
    data = data or load()
    trails = trail_rows()
    results = []
    for p in data["profiles"]:
        result = ProfileResult(
            p["id"], band(p["fitness"], p["experience"], p["miles"], p["climb"])
        )
        for trip in data["trips"]:
            plan = planner(p, trip)
            if plan is None or not plan.days:
                result.no_plan.append(trip["id"])
                continue
            result.plans += 1
            score_plan(result, trip["id"], plan, trails)
        results.append(result)
    return Report(results, len(data["trips"]))


def render(report: Report, data: dict[str, Any] | None = None) -> str:
    data = data or load()
    by_id = {p["id"]: p for p in data["profiles"]}
    columns = (
        "Profile",
        "Fitness, how often",
        "Recent hike",
        "Band",
        "Plans",
        "Hikes in band",
        "2-3 a day",
        "Hardest vs band",
    )
    lines = [
        "Planner fitness test: 20 hikers x 4 trips (typical weather, not a forecast)",
        "",
        "| " + " | ".join(columns) + " |",
        "|" + "---|" * len(columns),
    ]
    for r in report.profiles:
        p = by_id[r.profile_id]
        recent = f"{p['miles']} mi, {p['climb']} ft" if p["miles"] else "none"
        limit = "no limit" if r.band == inf else f"{r.band:.0f}"
        hardest = f"{max(r.closeness):.0%}" if r.closeness else "-"
        lines.append(
            f"| {r.profile_id} | {p['fitness']}, {p['experience']} | {recent} | {limit} | "
            f"{r.plans} of {report.trips} | {r.fit} of {r.hikes} ({r.share:.0%}) | "
            f"{r.days_two_to_three} of {r.days} | {hardest} |"
        )
    met = "MET" if report.passed else "NOT MET"
    lines += [
        "",
        f"Result: {report.summary()}",
        f"Target: at least {TARGET:.0%} of hikes within the band: {met}",
    ]
    close = [c for r in report.profiles for c in r.closeness]
    if close:
        median, top = statistics.median(close), max(close)
        lines.append(
            f"Hardest hike vs the band (hikers with a limit): median {median:.0%}, "
            f"max {top:.0%}"
        )
    lines.append(f"Days above the day limit: {len(report.days_over)}")
    for label, items in (
        ("No plan", report.no_plan),
        ("Too hard", report.too_hard),
        ("Day too hard", report.days_over),
    ):
        lines += [f"{label}: {x}" for x in items]
    return "\n".join(lines)


def main() -> int:
    data = load()
    report = run(data)
    print(render(report, data))
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
