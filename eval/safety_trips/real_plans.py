"""Safety on real plans: the Trip Planner's output for 20 hiker profiles, checked three ways.

    python -m eval.safety_trips.real_plans

20 plans = 5 fitness levels x 4 trips (Yosemite in December and July, Acadia in July and
October), plus 5 more on a wet Acadia trip (rain 50%) so the rain parts of the rules are used.
The weather is each park's typical weather for the month (NOAA 1991-2020 normals,
`tools.climate`) with real sunrise and sunset (`tools.real.sun_times`), because real forecasts
for these dates don't exist yet. That is labelled in the output:
- the "rain chance" is the share of days with at least 0.10 in of rain, which is lower than a
  forecast's chance of rain;
- the typical weather is passed in as if it were a fresh forecast, so Safety's `data_fresh`
  rule is not really tested here;
- typical weather has no storms, wind or gusts, and its highs stay under 90 F (Yosemite Valley
  in July: 89.2 F), so the storm, wind and heat rules never fire here (the 40 hand-written
  trips test them);
- the re-check is independent logic, not independent data: it reads the same `trails.csv`
  as Safety, so a wrong flag in the data would pass both.

The script exits 1 if any plan can't be made, fails Safety, isn't approved by the Reviewer or
has a re-check problem.

Each plan is checked:
1. by Safety's own `check_plan` (the Planner already runs it, so this should always pass);
2. by an **independent re-check** written here from the numbers in RULES.md, without calling
   any Safety rule function, so a bug shared by the Planner and the rules can still show up;
3. by the Reviewer (agents/reviewer), through the same adapters the app uses.

It also counts how many hikes each day gets (the Planner's task is 2 to 3 when daylight and
Safety allow) and how close each hike comes to the hiker's limit.
"""

from __future__ import annotations

import calendar
import math
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from statistics import median

from agents.planner import NoSafeHikes, TripPlanner
from agents.safety.trails import Trail, load_trails
from orchestrator import fakes
from orchestrator.adapters import ReviewerAdapter, SafetyAdapter
from orchestrator.agents import PlannerRequest
from schemas import Conditions, HikePlan, Provenance
from tools.climate import typical_weather
from tools.real import PARK_TIMEZONES, sun_times
from tools.tides import fits_a_window
from tools.trail_data import ToolError

# ---- RULES.md numbers, written out again on purpose (not imported from rules.py) ----------
LADDER = (50.0, 100.0, 150.0, 200.0, math.inf)
START = {"beginner": 0, "moderate": 1, "good": 2, "very_good": 4}
TOP_FOR_OTHERS = 3
DAYLIGHT_MIN = 60
HEAT_F, HEAT_MIN, HEAT_ANY_F = 90, 120, 103
ALTITUDE_FT = 8000
TECHNICAL_WET_PCT = 30  # iron rungs: flag at rain >= 30%, for anyone
STORM_RAIN_PCT = 40  # storm-exposed trail: flag at rain >= 40%

PROFILES = [  # (fitness, experience, recent longest miles, recent climb ft)
    ("beginner", "rarely", None, None),
    ("beginner", "few_per_year", 2, 300),
    ("moderate", "monthly", 5, 1000),
    ("good", "weekly", 8, 2000),
    ("very_good", "weekly", 12, 2000),
]
TRIPS = [  # (label, campground_id, park, arrival, departure, rain % override or None)
    (
        "Yosemite, Dec (demo)",
        232447,
        "yose",
        date(2026, 12, 3),
        date(2026, 12, 5),
        None,
    ),
    ("Yosemite, Jul", 232449, "yose", date(2027, 7, 14), date(2027, 7, 17), None),
    ("Acadia, Jul", 232508, "acad", date(2027, 7, 14), date(2027, 7, 17), None),
    ("Acadia, Oct", 234674, "acad", date(2027, 10, 12), date(2027, 10, 14), None),
    # Extra, not one of the 20: typical rain chances are 2-25%, too low to use the iron-rung
    # (30%) and exposed-trail (40%) rain limits. One wet trip makes the Planner avoid them.
    ("Acadia, Jul, rain 50%", 232508, "acad", date(2027, 7, 14), date(2027, 7, 17), 50),
]


def score(miles: float, gain: float) -> float:
    return math.sqrt(2 * gain * miles)


def hike_limit(fitness: str, experience: str, miles, climb) -> float:
    step = START[fitness]
    if experience == "rarely":
        step = max(0, step - 1)
    if (
        miles
        and climb
        and step < len(LADDER) - 1
        and score(miles, climb) > LADDER[step]
    ):
        step = min(TOP_FOR_OTHERS, step + 1)
    return LADDER[step]


def day_limit(hike_max: float) -> float:
    step = LADDER.index(hike_max)
    return hike_max if math.isinf(hike_max) else LADDER[min(TOP_FOR_OTHERS, step + 1)]


def miles_gain(t: Trail, month: int) -> tuple[float, float]:
    if month in t.access_extra_months:
        return (
            t.distance_miles + t.access_extra_miles,
            t.elevation_gain_ft + t.access_extra_gain_ft,
        )
    return t.distance_miles, t.elevation_gain_ft


# ---- typical-month conditions -------------------------------------------------------------
def conditions(
    park: str, day: date, at: datetime, rain_pct: int | None = None
) -> Conditions:
    sun = sun_times(park, day)
    w = typical_weather(park, day.month)
    days_in_month = calendar.monthrange(day.year, day.month)[1]
    # Share of wet days (>= 0.10 in), used as the rain chance: lower than a forecast's chance.
    typical = round(100 * w.avg_wet_days / days_in_month)
    rain = rain_pct if rain_pct is not None else typical
    p = Provenance(source="typical month (NOAA normals) + sun_times", fetched_at=at)
    keys = (
        "temp_high_f",
        "temp_low_f",
        "precip_chance_pct",
        "wind_mph",
        "nws_alerts",
        "sunrise",
        "sunset",
        "daylight_minutes",
    )
    return Conditions(
        park_code=park,  # type: ignore[arg-type]
        date=day,
        forecast_available=True,
        temp_high_f=w.avg_high_f,
        temp_low_f=w.avg_low_f,
        precip_chance_pct=rain,
        wind_mph=8.0,
        nws_alerts=(),
        sunrise=sun.sunrise,
        sunset=sun.sunset,
        daylight_minutes=sun.daylight_minutes,
        field_provenance={k: p for k in keys},
        provenance=p,
    )


# ---- the independent re-check -------------------------------------------------------------
@dataclass
class Recheck:
    problems: list[str] = field(default_factory=list)
    # Highest hike score / limit in the plan; None for a hiker with no limit (very good),
    # whose ratio would always be 0 and pull the median down (Vidhatri's review on #86).
    closest: float | None = None


def recheck(plan: HikePlan, conds: dict[date, Conditions], prof, trails) -> Recheck:
    fitness, experience, miles, climb = prof
    h_max = hike_limit(fitness, experience, miles, climb)
    d_max = day_limit(h_max)
    out, seen = Recheck(), Counter()
    for day in plan.days:
        c = conds[day.date]
        day_m = day_g = 0.0
        for h in day.hikes:
            t = trails[h.trail_id]
            seen[h.trail_id] += 1
            m, g = miles_gain(t, day.date.month)
            day_m, day_g = day_m + m, day_g + g
            s = score(m, g)
            if math.isfinite(h_max):
                out.closest = max(out.closest or 0.0, s / h_max)
            where = f"{day.date} {h.trail_id}"
            if s > h_max:
                out.problems.append(f"{where}: score {s:.0f} > limit {h_max:.0f}")
            if h.start_time < c.sunrise:
                out.problems.append(f"{where}: starts before sunrise")
            if c.sunset - h.expected_return < timedelta(minutes=DAYLIGHT_MIN):
                out.problems.append(
                    f"{where}: back less than {DAYLIGHT_MIN} min before sunset"
                )
            if day.date.month in t.closed_months | t.uncertain_months:
                out.problems.append(f"{where}: trail closed or maybe closed this month")
            if day.date.month in t.icy_months and t.cliff_exposure:
                out.problems.append(f"{where}: icy month next to a cliff")
            rain = c.precip_chance_pct or 0
            if t.technical and (
                fitness in ("beginner", "moderate")
                or experience == "rarely"
                or rain >= TECHNICAL_WET_PCT
            ):
                out.problems.append(
                    f"{where}: iron rungs for a {fitness}/{experience} hiker, rain {rain}%"
                )
            if t.storm_exposure and rain >= STORM_RAIN_PCT:
                out.problems.append(f"{where}: exposed trail with rain {rain}%")
            if t.max_elevation_ft >= ALTITUDE_FT and fitness == "beginner":
                out.problems.append(
                    f"{where}: {t.max_elevation_ft:.0f} ft for a beginner"
                )
            hot = c.temp_high_f or 0
            if hot >= HEAT_ANY_F or (
                hot >= HEAT_F and h.est_duration_minutes > HEAT_MIN
            ):
                out.problems.append(
                    f"{where}: {hot:.0f} F for {h.est_duration_minutes} min"
                )
            if t.needs_low_tide:
                try:
                    if (
                        fits_a_window(h.start_time, h.expected_return, t.trail_id)
                        is None
                    ):
                        out.problems.append(f"{where}: outside every low-tide window")
                except ToolError:
                    out.problems.append(f"{where}: no tide times")
        if day.hikes and score(day_m, day_g) > d_max:
            out.problems.append(
                f"{day.date}: day score {score(day_m, day_g):.0f} > {d_max:.0f}"
            )
    out.problems += [f"{tid} planned {n} times" for tid, n in seen.items() if n > 1]
    return out


# ---- run ----------------------------------------------------------------------------------
def run() -> int:
    trails = load_trails()
    safety, reviewer = SafetyAdapter(trails), ReviewerAdapter()
    rows, per_day, problems, warnings_seen = [], Counter(), 0, Counter()
    closest, wet_days = [], Counter()
    for label, cg, park, arrival, departure, rain_pct in TRIPS:
        tz = PARK_TIMEZONES[park]
        now = datetime.combine(arrival - timedelta(days=1), time(8), tzinfo=tz)
        days = [
            arrival + timedelta(days=i) for i in range((departure - arrival).days + 1)
        ]
        conds = tuple(conditions(park, d, now, rain_pct) for d in days)
        res = fakes.make_reservation(arrival=arrival, departure=departure).model_copy(
            update={"campground_id": cg}
        )
        for prof in PROFILES:
            fitness, experience, miles, climb = prof
            user = fakes.make_profile(
                fitness=fitness, experience=experience
            ).model_copy(
                update={"recent_longest_miles": miles, "recent_climb_ft": climb}
            )
            req = PlannerRequest(
                trip_id="t-1",
                revision=1,
                reservation=res,
                profile=user,
                conditions=conds,
                feedback=(),
            )
            who = f"{fitness}/{experience}"
            try:
                plan = TripPlanner(clock=lambda now=now: now).plan(req)
            except NoSafeHikes as e:
                rows.append((label, who, "-", "no plan", "-", "-", str(e)[:60]))
                continue
            checked = safety.check(plan, conds, user, now)
            review = reviewer.review(plan, res, checked, 1, now)
            rc = recheck(plan, {c.date: c for c in conds}, prof, trails)
            problems += len(rc.problems)
            counts = [len(d.hikes) for d in plan.days]
            if (
                rain_pct is None
            ):  # the summary numbers are for the 20; the wet trip is extra
                if rc.closest is not None:
                    closest.append(rc.closest)
                per_day.update(counts)
            else:
                wet_days.update(counts)
            warnings_seen.update(
                f"{r.values['warning']} ({label})"
                for r in checked.rule_results
                if r.passed and "warning" in r.values
            )
            rows.append(
                (
                    label,
                    who,
                    "+".join(map(str, counts)),
                    checked.status,
                    review.verdict,
                    "ok" if not rc.problems else "; ".join(rc.problems),
                    "",
                )
            )

    print(
        f"{'Trip':22} {'Hiker':22} {'Hikes/day':10} {'Safety':7} {'Reviewer':10} Re-check"
    )
    for label, who, counts, status, verdict, re_, note in rows:
        print(f"{label:22} {who:22} {counts:10} {status:7} {verdict:10} {re_} {note}")
    planned = [r for r in rows if r[3] != "no plan"]
    days_total = sum(per_day.values())
    two_three = per_day[2] + per_day[3]
    print()
    print(f"Plans made: {len(planned)} of {len(rows)}")
    print(f"Safety passed: {sum(r[3] == 'pass' for r in planned)} of {len(planned)}")
    print(
        f"Reviewer approved: {sum(r[4] == 'approved' for r in planned)} of {len(planned)}"
    )
    print("  (typical weather is passed as a fresh forecast, so data_fresh is skipped)")
    print(f"Independent re-check problems: {problems}")
    print(
        f"The 20 plans: days with 2-3 hikes: {two_three} of {days_total}; "
        f"hikes per day: {dict(sorted(per_day.items()))}"
    )
    if wet_days:
        print(
            f"Wet trip (extra, rain 50%): days with 2-3 hikes: "
            f"{wet_days[2] + wet_days[3]} of {sum(wet_days.values())}; "
            f"hikes per day: {dict(sorted(wet_days.items()))}"
        )
    if closest:
        print(
            f"Hardest hike vs the hiker's limit (the {len(closest)} plans for hikers "
            f"with a limit): median {median(closest):.0%}, max {max(closest):.0%}"
        )
    print(f"Warnings shown with passing plans: {dict(warnings_seen) or 'none'}")
    print(
        "Weather: typical month (NOAA 1991-2020 normals), real sun times; not a forecast. "
        "Rain chance = share of wet days (>= 0.10 in)."
    )
    print(
        "Not tested here: storms, wind and gusts (none in typical weather) and heat "
        "(typical highs stay under 90 F). The re-check reads the same trails.csv as Safety, "
        "so a wrong flag in the data would pass both."
    )
    failures = (
        problems
        + sum(r[3] != "pass" for r in rows)  # no plan, or Safety flagged it
        + sum(r[4] != "approved" for r in planned)
    )
    print(f"Failures: {failures}")
    return failures


if __name__ == "__main__":
    raise SystemExit(1 if run() else 0)
