"""Placeholder versions of the Planner's tools (TOOLS.md, due Fri Nov 13).

Same names, inputs and output models as the real tools, but the NUMBERS ARE FIXED SAMPLES, not
measurements. Every answer says `source = "mcp:placeholder"`, which the Reviewer rejects outside
test and demo mode, so fake numbers can never reach a real user's plan.

What is real here: trail IDs, names, parks and route types (read from data/clean/trails.csv), so
the Planner can be built against the real trail list, and all input checks (unknown IDs, naive
times, pace range, trail in the other park) behave exactly like the real tools.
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

# Fixed sample numbers (NOT measurements).
SAMPLE_DISTANCE_MILES = 3.0
SAMPLE_GAIN_FT = 500
SAMPLE_MOVING_MINUTES = 90  # at pace_factor 1.0
SAMPLE_SUNRISE = time(7, 0)
SAMPLE_SUNSET = time(17, 0)
SAMPLE_DRIVE_MINUTES = 15
SAMPLE_DRIVE_MILES = 6.0
REST_MINUTES_PER_HOUR = 10  # the real rule from TOOLS.md, so durations look realistic


class ToolError(ValueError):
    """A plain, specific error for the caller (e.g. an unknown trail ID). Never guessed around."""


@cache
def _trails() -> dict[str, dict[str, str]]:
    with TRAILS_CSV.open(encoding="utf-8") as f:
        return {r["trail_id"]: r for r in csv.DictReader(f)}


def _trail(trail_id: str) -> dict[str, str]:
    row = _trails().get(trail_id)
    if row is None:
        raise ToolError(f"unknown trail_id: {trail_id}")
    return row


def _provenance() -> Provenance:
    return Provenance(source=PLACEHOLDER, fetched_at=datetime.now(UTC))


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ToolError(f"{name} must include a timezone (e.g. -07:00)")


# ---------- 1. list_trails ----------


def list_trails(park_code: str, date: date | None = None) -> list[TrailInfo]:
    if park_code not in PARK_TIMEZONES:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")
    on_date = date is not None
    return [
        TrailInfo(
            trail_id=tid,
            name=row["name"],
            distance_miles=SAMPLE_DISTANCE_MILES,
            elevation_gain_ft=SAMPLE_GAIN_FT,
            difficulty="moderate",
            technical=False,
            cliff_exposure=False,
            storm_exposure=False,
            overlaps_with=(),
            hazards=("placeholder: hazards come with the real tool",),
            trailhead_lat=float(row["trailhead_lat"]),
            trailhead_lon=float(row["trailhead_lon"]),
            open_on_date=True if on_date else None,
            recommended_on_date=True if on_date else None,
            icy_on_date=False if on_date else None,
            access_extra_on_date=AccessExtra(miles=0.0, gain_ft=0) if on_date else None,
            provenance=_provenance(),
        )
        for tid, row in _trails().items()
        if row["park_code"] == park_code
    ]


# ---------- 2. hike_times ----------


def hike_times(
    trail_id: str, start_time: datetime, pace_factor: float = 1.0
) -> HikeTimes:
    row = _trail(trail_id)
    _require_aware(start_time, "start_time")
    if not 0.5 <= pace_factor <= 2.0:
        raise ToolError(f"pace_factor must be between 0.5 and 2.0, got {pace_factor}")
    start = start_time.astimezone(PARK_TIMEZONES[row["park_code"]])
    moving = math.ceil(SAMPLE_MOVING_MINUTES * pace_factor)
    rest = math.ceil(moving * REST_MINUTES_PER_HOUR / 60)
    total = math.ceil((moving + rest) / 5) * 5
    turnaround = None
    if row["route_type"] == "out_and_back":
        turnaround = start + timedelta(minutes=moving // 2)
    return HikeTimes(
        trail_id=trail_id,
        distance_miles=SAMPLE_DISTANCE_MILES,
        elevation_gain_ft=SAMPLE_GAIN_FT,
        access_extra_included=False,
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


def driving_time(campground_id: int, trail_id: str) -> DrivingTime:
    if campground_id not in CAMPGROUND_PARK:
        raise ToolError(f"unknown campground_id: {campground_id}")
    row = _trail(trail_id)
    if row["park_code"] != CAMPGROUND_PARK[campground_id]:
        raise ToolError(
            f"{trail_id} is not in the same park as campground {campground_id}"
        )
    return DrivingTime(
        campground_id=campground_id,
        trail_id=trail_id,
        minutes=SAMPLE_DRIVE_MINUTES,
        miles=SAMPLE_DRIVE_MILES,
        provenance=_provenance(),
    )
