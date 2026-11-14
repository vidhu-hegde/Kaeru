"""Placeholder versions of the Planner's tools (TOOLS.md), until the real ones land on Nov 17.

Same names, inputs and output models as the real tools. Every answer says
`source = "mcp:placeholder"`, which the Reviewer rejects outside test and demo mode, so these
numbers can never reach a real user's plan.

What is REAL already (read from data/clean/trails.csv):
- the trail list and every trail column: distance, climb, difficulty, technical, cliff and storm
  exposure, overlaps, hazards, trailheads, and the season, icy and winter-access months
- the *_on_date answers, using the same rule as Safety's `season` check
- the distance and climb `hike_times` returns, including the winter access walk
- all input checks (unknown IDs, naive times, pace range, the other park, one starting point)

What is still a SAMPLE until Nov 17:
- hike times: Naismith's rule (20 min per mile + 30 min per 1,000 ft) instead of Tobler on the
  real elevation profile
- sun times: 07:00 and 17:00 every day
- driving: 15 min / 6.0 mi per leg (0 for the same trailhead)
"""

from __future__ import annotations

import csv
import math
from datetime import UTC, date, datetime, time, timedelta
from functools import cache
from pathlib import Path

from .models import (
    CAMPGROUND_PARK,
    PARK_TIMEZONES,
    AccessExtra,
    DaylightLeft,
    DrivingTime,
    HikeTimes,
    Provenance,
    SunTimes,
    TrailInfo,
)

TRAILS_CSV = Path(__file__).resolve().parents[1] / "data" / "clean" / "trails.csv"
PLACEHOLDER = "mcp:placeholder"
NO_HAZARDS = "none listed by NPS"  # what trails.csv says when NPS lists no hazards

# Sample numbers (NOT measurements).
SAMPLE_MINUTES_PER_MILE = 20  # Naismith's rule: 3 mi/h ...
SAMPLE_MINUTES_PER_1000_FT = 30  # ... plus 30 min per 1,000 ft of climb
SAMPLE_SUNRISE = time(7, 0)
SAMPLE_SUNSET = time(17, 0)
SAMPLE_DRIVE_MINUTES = 15
SAMPLE_DRIVE_MILES = 6.0
REST_MINUTES_PER_HOUR = 10  # the real rule from TOOLS.md


class ToolError(ValueError):
    """A plain, specific error for the caller (e.g. an unknown trail ID). Never guessed around."""


# ---------- reading trails.csv ----------


@cache
def _trails() -> dict[str, dict[str, str]]:
    with TRAILS_CSV.open(encoding="utf-8") as f:
        return {r["trail_id"]: r for r in csv.DictReader(f)}


def _trail(trail_id: str) -> dict[str, str]:
    row = _trails().get(trail_id)
    if row is None:
        raise ToolError(f"unknown trail_id: {trail_id}")
    return row


def _months(text: str) -> frozenset[int]:
    return frozenset(int(m) for m in text.split(";") if m.strip())


def _list(text: str, sep: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in text.split(sep) if p.strip())


def _number(text: str) -> float:
    return float(text) if text.strip() else 0.0


def _access_extra(row: dict[str, str], month: int) -> AccessExtra:
    """Extra walking to reach the trailhead in this month (e.g. Mariposa Grove in winter)."""
    if month in _months(row["access_extra_months"]):
        return AccessExtra(
            miles=_number(row["access_extra_miles"]),
            gain_ft=round(_number(row["access_extra_gain_ft"])),
        )
    return AccessExtra(miles=0.0, gain_ft=0)


def is_open(row: dict[str, str], month: int) -> bool:
    """Same rule as Safety's `season` check: usual AND possible closure months count as closed."""
    return month not in _months(row["closed_months"]) | _months(row["uncertain_months"])


def _provenance() -> Provenance:
    return Provenance(source=PLACEHOLDER, fetched_at=datetime.now(UTC))


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ToolError(f"{name} must include a timezone (e.g. -07:00)")


# ---------- 1. list_trails ----------


def list_trails(park_code: str, date: date | None = None) -> list[TrailInfo]:
    if park_code not in PARK_TIMEZONES:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")
    out = []
    for tid, row in _trails().items():
        if row["park_code"] != park_code:
            continue
        month = date.month if date is not None else None
        hazards = () if row["hazards"] == NO_HAZARDS else _list(row["hazards"], " | ")
        out.append(
            TrailInfo(
                trail_id=tid,
                name=row["name"],
                distance_miles=float(row["distance_miles"]),
                elevation_gain_ft=int(row["elevation_gain_ft"]),
                difficulty=row["difficulty"],
                technical=row["technical"] == "True",
                cliff_exposure=row["cliff_exposure"] == "True",
                storm_exposure=row["storm_exposure"] == "True",
                overlaps_with=_list(row["overlaps_with"], ";"),
                hazards=hazards,
                trailhead_lat=float(row["trailhead_lat"]),
                trailhead_lon=float(row["trailhead_lon"]),
                open_on_date=None if month is None else is_open(row, month),
                recommended_on_date=(
                    None if month is None else month in _months(row["season_ok_months"])
                ),
                icy_on_date=None
                if month is None
                else month in _months(row["icy_months"]),
                access_extra_on_date=None
                if month is None
                else _access_extra(row, month),
                provenance=_provenance(),
            )
        )
    return out


# ---------- 2. hike_times ----------


def hike_times(
    trail_id: str, start_time: datetime, pace_factor: float = 1.0
) -> HikeTimes:
    row = _trail(trail_id)
    _require_aware(start_time, "start_time")
    if not 0.5 <= pace_factor <= 2.0:
        raise ToolError(f"pace_factor must be between 0.5 and 2.0, got {pace_factor}")
    start = start_time.astimezone(PARK_TIMEZONES[row["park_code"]])
    extra = _access_extra(row, start.month)
    miles = float(row["distance_miles"]) + extra.miles
    gain = int(row["elevation_gain_ft"]) + extra.gain_ft
    moving = math.ceil(
        (miles * SAMPLE_MINUTES_PER_MILE + gain / 1000 * SAMPLE_MINUTES_PER_1000_FT)
        * pace_factor
    )
    rest = math.ceil(moving * REST_MINUTES_PER_HOUR / 60)
    total = math.ceil((moving + rest) / 5) * 5
    turnaround = None
    if row["route_type"] == "out_and_back":
        turnaround = start + timedelta(minutes=moving // 2)
    return HikeTimes(
        trail_id=trail_id,
        name=row["name"],
        distance_miles=round(miles, 2),
        elevation_gain_ft=gain,
        access_extra_included=extra.miles > 0,
        pace_factor=pace_factor,
        moving_minutes=moving,
        rest_minutes=rest,
        est_duration_minutes=total,
        start_time=start,
        turnaround_time=turnaround,
        expected_return=start + timedelta(minutes=total),
        provenance=_provenance(),
    )


# ---------- 3. sun_times ----------


def sun_times(park_code: str, date: date) -> SunTimes:
    if park_code not in PARK_TIMEZONES:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")
    tz = PARK_TIMEZONES[park_code]
    sunrise = datetime.combine(date, SAMPLE_SUNRISE, tz)
    sunset = datetime.combine(date, SAMPLE_SUNSET, tz)
    return SunTimes(
        park_code=park_code,
        date=date,
        sunrise=sunrise,
        sunset=sunset,
        daylight_minutes=int((sunset - sunrise).total_seconds() // 60),
        provenance=_provenance(),
    )


# ---------- 4. daylight_left ----------


def daylight_left(park_code: str, date: date, time: datetime) -> DaylightLeft:
    _require_aware(time, "time")
    sun = sun_times(park_code, date)
    local = time.astimezone(PARK_TIMEZONES[park_code])
    return DaylightLeft(
        park_code=park_code,
        time=local,
        sunset=sun.sunset,
        minutes_left=math.floor((sun.sunset - local).total_seconds() / 60),
        provenance=_provenance(),
    )


# ---------- 7. driving_time ----------


def driving_time(
    trail_id: str, campground_id: int | None = None, from_trail_id: str | None = None
) -> DrivingTime:
    to = _trail(trail_id)
    if (campground_id is None) == (from_trail_id is None):
        raise ToolError("give exactly one of campground_id or from_trail_id")
    if campground_id is not None:
        if campground_id not in CAMPGROUND_PARK:
            raise ToolError(f"unknown campground_id: {campground_id}")
        if to["park_code"] != CAMPGROUND_PARK[campground_id]:
            raise ToolError(
                f"{trail_id} is not in the same park as campground {campground_id}"
            )
        minutes, miles = SAMPLE_DRIVE_MINUTES, SAMPLE_DRIVE_MILES
    else:
        start = _trail(from_trail_id)
        if start["park_code"] != to["park_code"]:
            raise ToolError(f"{trail_id} is not in the same park as {from_trail_id}")
        same_trailhead = (start["trailhead_lat"], start["trailhead_lon"]) == (
            to["trailhead_lat"],
            to["trailhead_lon"],
        )
        minutes, miles = (
            (0, 0.0) if same_trailhead else (SAMPLE_DRIVE_MINUTES, SAMPLE_DRIVE_MILES)
        )
    return DrivingTime(
        from_campground_id=campground_id,
        from_trail_id=from_trail_id,
        trail_id=trail_id,
        minutes=minutes,
        miles=miles,
        provenance=_provenance(),
    )
