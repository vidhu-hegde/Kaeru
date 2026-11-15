"""Real tools against inputs with KNOWN CORRECT ANSWERS (plan item, Nov 17). Offline."""

import csv
import json
import math
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tools import call_tool, real, sun, tobler
from tools.trail_data import profile, trails

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = Path(__file__).parent / "fixtures"
TZ = {"yose": ZoneInfo("America/Los_Angeles"), "acad": ZoneInfo("America/New_York")}

# ---------- Tobler's hiking function: exact answers from the formula ----------


@pytest.mark.parametrize(
    ("slope", "kmh"),
    [
        (-0.05, 6.0),  # fastest: gentle 5% downhill
        (0.0, 6 * math.exp(-0.175)),  # flat: about 5.04 km/h
        (0.10, 6 * math.exp(-0.525)),  # 10% uphill: about 3.55 km/h
        (-0.15, 6 * math.exp(-0.35)),  # 15% downhill: about 4.23 km/h
    ],
)
def test_tobler_speed_matches_the_formula(slope: float, kmh: float) -> None:
    assert tobler.speed_kmh(slope) == pytest.approx(kmh)


def test_tobler_flat_kilometre_takes_about_12_minutes() -> None:
    assert tobler.minutes_for([(0, 100), (1000, 100)]) == pytest.approx(11.9, abs=0.05)


def test_tobler_uphill_is_slower_than_back_down() -> None:
    up = [(0, 0), (1000, 100)]  # 10% climb
    assert tobler.minutes_for(up) > tobler.minutes_for(tobler.reversed_profile(up))


def test_tobler_caps_elevation_glitches_at_45_degrees() -> None:
    # A 300 m "cliff" in 30 m is a data glitch; it counts as a 45-degree slope, not worse.
    assert tobler.minutes_for([(0, 0), (30, 300)]) == pytest.approx(
        tobler.minutes_for([(0, 0), (30, 30)])
    )


# ---------- sunrise and sunset: US Naval Observatory answers ----------

USNO = json.loads((FIXTURES / "usno_sun_times.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "answer", USNO["answers"], ids=lambda a: f"{a['park_code']}-{a['date']}"
)
def test_sun_times_match_the_us_naval_observatory(answer: dict) -> None:
    day = date.fromisoformat(answer["date"])
    rise, sets = sun.sunrise_sunset(answer["park_code"], day, TZ[answer["park_code"]])

    def minutes(hhmm: str) -> int:
        h, m = (int(x) for x in hhmm[:5].split(":"))
        return h * 60 + m

    assert abs(rise.hour * 60 + rise.minute - minutes(answer["sunrise"])) <= 2
    assert abs(sets.hour * 60 + sets.minute - minutes(answer["sunset"])) <= 2


def test_demo_day_sunset_in_yosemite_is_1639() -> None:
    out = call_tool("sun_times", {"park_code": "yose", "date": "2026-12-03"})
    assert out["sunset"] == "2026-12-03T16:39:00-08:00"
    assert out["sunrise"] == "2026-12-03T06:57:00-08:00"
    assert out["daylight_minutes"] == 582


# ---------- hike times: NPS published times ----------

# NPS published durations in hours: Yosemite trail pages; Acadia "Things To Do" duration field.
NPS_HOURS = {
    "yose-vernal-footbridge": (1, 1.5),
    "yose-mist-vernal": (3, 3),
    "yose-mist-nevada": (5, 6),
    "yose-sentinel-dome": (1, 2),
    "yose-taft-point": (1, 2),
    "yose-dewey-point": (4, 5),
    "yose-mirror-lake": (1, 1),
    "yose-lower-yosemite-fall": (0.5, 0.5),
    "yose-grizzly-giant": (1.5, 2),
    "acad-beehive": (1, 3),
    "acad-wonderland": (0.5, 1),
    "acad-ship-harbor": (0.5, 1),
    "acad-ocean-path": (2, 4),
    "acad-great-head": (2, 4),
    "acad-st-sauveur-acadia": (2, 4),
    "acad-precipice": (2, 3),
    "acad-jordan-pond-path": (1, 3),
    "acad-gorham-mountain": (1, 3),
    "acad-flying-mountain": (1, 2),
    "acad-cadillac-south-ridge": (2, 4),
    "acad-cadillac-north-ridge": (2, 4),
    "acad-bubbles": (1, 1.5),
    "acad-beech-mountain": (1, 2),
    "acad-bar-island": (0.75, 1.5),
}


def _hours(trail_id: str) -> float:
    # NPS times are trailhead to trailhead, so compare without any access walk.
    return real.trail_only_minutes(trail_id) / 60


def test_hike_times_match_nps_published_times() -> None:
    within = [
        t for t, (lo, hi) in NPS_HOURS.items() if lo * 0.9 <= _hours(t) <= hi * 1.1
    ]
    # 21 of 24 at the calibrated trail factor (1.4); keep at least 20 so a change is noticed.
    assert len(within) >= 20, sorted(set(NPS_HOURS) - set(within))


# NPS's 2-4 h for the 1.9-mile Great Head loop includes time on Sand Beach, not just walking.
NOT_WALKING_TIME = {"acad-great-head"}


def test_hike_times_are_never_far_too_fast() -> None:
    # Too fast is the unsafe direction (daylight and check-in use expected_return).
    for trail_id, (lo, _) in NPS_HOURS.items():
        if trail_id in NOT_WALKING_TIME:
            continue
        assert _hours(trail_id) >= lo * 0.5, trail_id


def test_every_trail_has_a_profile_and_a_time() -> None:
    start = datetime(2027, 7, 10, 8, 0, tzinfo=TZ["yose"])
    for trail_id in trails():
        assert len(profile(trail_id)) > 2
        assert real.hike_times(trail_id, start).est_duration_minutes > 0


def test_turnaround_is_before_return_and_slower_pace_takes_longer() -> None:
    start = "2027-07-10T08:00:00-07:00"
    normal = call_tool(
        "hike_times", {"trail_id": "yose-mist-nevada", "start_time": start}
    )
    slow = call_tool(
        "hike_times",
        {"trail_id": "yose-mist-nevada", "start_time": start, "pace_factor": 1.5},
    )
    assert normal["start_time"] < normal["turnaround_time"] < normal["expected_return"]
    assert slow["est_duration_minutes"] > normal["est_duration_minutes"]


def test_uphill_half_is_slower_out_than_back() -> None:
    # Mist Trail to Nevada Fall climbs on the way out, so the turnaround is past the halfway time.
    out = real.hike_times(
        "yose-mist-nevada", datetime(2027, 7, 10, 8, tzinfo=TZ["yose"])
    )
    to_far_end = (out.turnaround_time - out.start_time).total_seconds() / 60
    assert to_far_end > out.est_duration_minutes / 2


# ---------- driving table ----------

DRIVING = list(
    csv.DictReader(
        (ROOT / "data" / "clean" / "driving_times.csv").open(encoding="utf-8")
    )
)


def test_driving_table_covers_every_leg() -> None:
    # 2 campgrounds + 15 trailheads per park, driving to each of the 15 trailheads.
    assert len(DRIVING) == 2 * (17 * 15 - 15)
    assert all(r["source"] and r["fetched_at"] for r in DRIVING)


def test_glacier_point_road_trailheads_are_about_an_hour_from_the_valley() -> None:
    # NPS: Glacier Point is about an hour's drive from Yosemite Valley.
    out = call_tool(
        "driving_time", {"campground_id": 232447, "trail_id": "yose-sentinel-dome"}
    )
    assert 50 <= out["minutes"] <= 80
    assert "osrm" in out["provenance"]["source"]


def test_driving_is_real_and_says_where_it_came_from() -> None:
    near = call_tool(
        "driving_time", {"campground_id": 232508, "trail_id": "acad-precipice"}
    )
    far = call_tool(
        "driving_time", {"campground_id": 234674, "trail_id": "acad-precipice"}
    )
    # Blackwoods is on the east side near the Precipice; Seawall is across the island.
    assert 5 <= near["minutes"] < far["minutes"] <= 60
    out = near
    assert out["provenance"]["source"].startswith("mcp:driving_time (openrouteservice")


# ---------- Happy Isles: closed to cars (Sahana on #42) ----------


@pytest.mark.parametrize(
    "trail_id", ["yose-vernal-footbridge", "yose-mist-vernal", "yose-mist-nevada"]
)
def test_happy_isles_hikes_include_the_walk_from_the_road_all_year(
    trail_id: str,
) -> None:
    base = float(trails()[trail_id]["distance_miles"])
    for month in (1, 7):  # winter and summer alike
        start = datetime(2027, month, 10, 8, 0, tzinfo=TZ["yose"])
        out = real.hike_times(trail_id, start)
        assert out.access_extra_included is True
        assert out.distance_miles == pytest.approx(base + 1.88)


def test_the_walk_makes_the_footbridge_hike_longer_than_the_trail_alone() -> None:
    # Trail alone (1.73 mi) at the calibrated pace is about 75 min; with 1.88 mi of road
    # walk it must be noticeably longer, never the too-fast direction.
    out = real.hike_times(
        "yose-vernal-footbridge", datetime(2027, 7, 10, 8, 0, tzinfo=TZ["yose"])
    )
    assert out.est_duration_minutes >= 120
