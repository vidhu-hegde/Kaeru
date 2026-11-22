"""The real Planner tools (TOOLS.md): every number is measured or calculated by code.

- list_trails: data/clean/trails.csv (OpenStreetMap routes, USGS elevation, NPS seasons)
- hike_times: Tobler's hiking function on the trail's USGS elevation profile, with a trail factor
  calibrated on NPS published hike times, plus rest (see HIKE_TRAIL_FACTOR)
- sun_times / daylight_left: NOAA solar position method (matches the US Naval Observatory)
- driving_time: OpenRouteService driving table in data/clean/driving_times.csv
"""

from __future__ import annotations

import json
import math
from datetime import UTC, date, datetime, timedelta
from functools import cache

from . import driving, sun, tobler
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
from .trail_data import (
    NO_HAZARDS,
    ROOT,
    ToolError,
    access_extra,
    is_open,
    months,
    profile,
    require_aware,
    split_list,
    trail,
    trails,
)

# Tobler's speeds are for steady walking. Real trail hikes also have stairs, rough footing, crowds
# and stops to look. One factor, calibrated on the NPS published times for 24 of our trails, turns
# Tobler moving time into trail time: at 1.4, 21 of 24 fall within the NPS range (+/-10%), versus
# 13 of 24 with no factor (all of the misses were too fast, the unsafe direction).
# See tests/hussain/test_real_tools.py::test_hike_times_match_nps_published_times.
HIKE_TRAIL_FACTOR = 1.4
REST_MINUTES_PER_HOUR = 10  # TOOLS.md: 10 min of rest per hour of moving time, prorated

SOURCE_TRAILS = "mcp:list_trails (data/clean/trails.csv)"
SOURCE_HIKE = "mcp:hike_times (Tobler)"
SOURCE_HIKE_FLOOR = "mcp:hike_times (Tobler, raised to the NPS minimum time)"
NPS_TIMES_FILE = ROOT / "data" / "manual" / "nps_hike_times.json"


@cache
def nps_min_minutes() -> dict[str, float]:
    """NPS's shortest published time per trail, in minutes (trailhead to trailhead).

    The floor Supriya chose on #82: a planned hike is never shorter than this. A time that is too
    short is the unsafe direction twice over: the before-dark check uses the planned return, and
    the Check-in timer would report a hiker late who is on a normal pace (false alarm to their
    emergency contacts). Only the 24 trails with an NPS time have a floor.
    """
    hours = json.loads(NPS_TIMES_FILE.read_text(encoding="utf-8"))["hours"]
    return {trail_id: lo * 60 for trail_id, (lo, _hi) in hours.items()}


SOURCE_SUN = "mcp:sun_times (solar position)"
SOURCE_DAYLIGHT = "mcp:daylight_left (solar position)"
SOURCE_DRIVE = "mcp:driving_time ({})"


def _now() -> datetime:
    return datetime.now(UTC)


def _check_park(park_code: str) -> None:
    if park_code not in PARK_TIMEZONES:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")


def _data_time(text: str) -> datetime:
    """A table's fetched_at ("2026-11-12 00:31 UTC") as an aware datetime."""
    return datetime.strptime(text, "%Y-%m-%d %H:%M UTC").replace(tzinfo=UTC)


# ---------- 1. list_trails ----------


def list_trails(park_code: str, date: date | None = None) -> list[TrailInfo]:
    _check_park(park_code)
    out = []
    for tid, row in trails().items():
        if row["park_code"] != park_code:
            continue
        month = date.month if date is not None else None
        hazards = (
            () if row["hazards"] == NO_HAZARDS else split_list(row["hazards"], " | ")
        )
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
                overlaps_with=split_list(row["overlaps_with"], ";"),
                hazards=hazards,
                trailhead_lat=float(row["trailhead_lat"]),
                trailhead_lon=float(row["trailhead_lon"]),
                open_on_date=None if month is None else is_open(row, month),
                recommended_on_date=(
                    None if month is None else month in months(row["season_ok_months"])
                ),
                icy_on_date=None
                if month is None
                else month in months(row["icy_months"]),
                access_extra_on_date=None
                if month is None
                else access_extra(row, month),
                provenance=Provenance(
                    source=SOURCE_TRAILS, fetched_at=_data_time(row["fetched_at"])
                ),
            )
        )
    return out


# ---------- 2. hike_times ----------


def _round_up_5(minutes: float) -> int:
    return math.ceil(minutes / 5) * 5


def trail_only_minutes(trail_id: str, pace_factor: float = 1.0) -> int:
    """Hike time from trailhead to trailhead, without any access walk.

    This is what NPS published times measure, so it is what the trail factor is calibrated on.
    """
    row = trail(trail_id)
    path = list(profile(trail_id))
    minutes = tobler.minutes_for(path)
    if row["route_type"] == "out_and_back":
        minutes += tobler.minutes_for(tobler.reversed_profile(path))
    moving = math.ceil(minutes * HIKE_TRAIL_FACTOR * pace_factor)
    return _round_up_5(moving + math.ceil(moving * REST_MINUTES_PER_HOUR / 60))


def hike_times(
    trail_id: str, start_time: datetime, pace_factor: float = 1.0
) -> HikeTimes:
    row = trail(trail_id)
    require_aware(start_time, "start_time")
    if not 0.5 <= pace_factor <= 2.0:
        raise ToolError(f"pace_factor must be between 0.5 and 2.0, got {pace_factor}")
    start = start_time.astimezone(PARK_TIMEZONES[row["park_code"]])
    extra: AccessExtra = access_extra(row, start.month)

    # Moving time with Tobler on the real profile (walked back too for out-and-back).
    path = list(profile(trail_id))
    out_minutes = tobler.minutes_for(path)
    back_minutes = (
        tobler.minutes_for(tobler.reversed_profile(path))
        if row["route_type"] == "out_and_back"
        else 0.0
    )
    access_in = access_out = 0.0
    if extra.miles > 0:  # winter access walk: half each way, the climb on the way in
        leg = tobler.uniform_profile(extra.miles / 2, extra.gain_ft)
        access_in = tobler.minutes_for(leg)
        access_out = tobler.minutes_for(tobler.reversed_profile(leg))

    scale = HIKE_TRAIL_FACTOR * pace_factor
    moving = math.ceil((access_in + out_minutes + back_minutes + access_out) * scale)
    rest = math.ceil(moving * REST_MINUTES_PER_HOUR / 60)
    total = _round_up_5(moving + rest)

    # Floor (#82): the trail part is never shorter than NPS's shortest time. A slower hiker's
    # floor grows with their pace; a faster hiker's stays at the NPS time. Any winter access walk
    # is added on top, since NPS times are trailhead to trailhead.
    with_rest = 1 + REST_MINUTES_PER_HOUR / 60
    floored = False
    if trail_id in nps_min_minutes():
        trail_floor = nps_min_minutes()[trail_id] * max(1.0, pace_factor)
        access = (access_in + access_out) * scale * with_rest
        floor_total = _round_up_5(trail_floor + access)
        if floor_total > total:
            stretch = floor_total / total
            total, floored = floor_total, True

    turnaround = None
    if row["route_type"] == "out_and_back":
        to_far_end = (access_in + out_minutes) * scale * with_rest
        if floored:  # the slower pace applies to both halves
            to_far_end *= stretch
        turnaround = start + timedelta(minutes=math.floor(to_far_end))

    return HikeTimes(
        trail_id=trail_id,
        name=row["name"],
        distance_miles=round(float(row["distance_miles"]) + extra.miles, 2),
        elevation_gain_ft=int(row["elevation_gain_ft"]) + extra.gain_ft,
        access_extra_included=extra.miles > 0,
        pace_factor=pace_factor,
        moving_minutes=moving,
        rest_minutes=rest,
        est_duration_minutes=total,
        start_time=start,
        turnaround_time=turnaround,
        expected_return=start + timedelta(minutes=total),
        provenance=Provenance(
            source=SOURCE_HIKE_FLOOR if floored else SOURCE_HIKE, fetched_at=_now()
        ),
    )


# ---------- 3. sun_times ----------


def sun_times(park_code: str, date: date) -> SunTimes:
    _check_park(park_code)
    sunrise, sunset = sun.sunrise_sunset(park_code, date, PARK_TIMEZONES[park_code])
    return SunTimes(
        park_code=park_code,
        date=date,
        sunrise=sunrise,
        sunset=sunset,
        daylight_minutes=int((sunset - sunrise).total_seconds() // 60),
        provenance=Provenance(source=SOURCE_SUN, fetched_at=_now()),
    )


# ---------- 4. daylight_left ----------


def daylight_left(park_code: str, date: date, time: datetime) -> DaylightLeft:
    require_aware(time, "time")
    sun_answer = sun_times(park_code, date)
    local = time.astimezone(PARK_TIMEZONES[park_code])
    return DaylightLeft(
        park_code=park_code,
        time=local,
        sunset=sun_answer.sunset,
        minutes_left=math.floor((sun_answer.sunset - local).total_seconds() / 60),
        provenance=Provenance(source=SOURCE_DAYLIGHT, fetched_at=_now()),
    )


# ---------- 7. driving_time ----------


def driving_time(
    trail_id: str, campground_id: int | None = None, from_trail_id: str | None = None
) -> DrivingTime:
    to = trail(trail_id)
    if (campground_id is None) == (from_trail_id is None):
        raise ToolError("give exactly one of campground_id or from_trail_id")
    if campground_id is not None:
        if campground_id not in CAMPGROUND_PARK:
            raise ToolError(f"unknown campground_id: {campground_id}")
        if to["park_code"] != CAMPGROUND_PARK[campground_id]:
            raise ToolError(
                f"{trail_id} is not in the same park as campground {campground_id}"
            )
        start_id = str(campground_id)
    else:
        start = trail(from_trail_id)
        if start["park_code"] != to["park_code"]:
            raise ToolError(f"{trail_id} is not in the same park as {from_trail_id}")
        if (start["trailhead_lat"], start["trailhead_lon"]) == (
            to["trailhead_lat"],
            to["trailhead_lon"],
        ):
            return DrivingTime(
                from_campground_id=None,
                from_trail_id=from_trail_id,
                trail_id=trail_id,
                minutes=0,
                miles=0.0,
                provenance=Provenance(
                    source=SOURCE_DRIVE.format("same trailhead"), fetched_at=_now()
                ),
            )
        start_id = from_trail_id
    leg = driving.lookup(start_id, trail_id)
    return DrivingTime(
        from_campground_id=campground_id,
        from_trail_id=from_trail_id,
        trail_id=trail_id,
        minutes=int(leg["minutes"]),
        miles=float(leg["miles"]),
        provenance=Provenance(
            source=SOURCE_DRIVE.format(leg["source"]),
            fetched_at=_data_time(leg["fetched_at"]),
        ),
    )
