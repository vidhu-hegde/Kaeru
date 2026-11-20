"""The Trip Planner and Bar Island's low-tide crossing (promised on #55 and #89).

Bar Island (`acad-bar-island`) is safe only when the hike goes out AND comes back across the
gravel bar inside one low-tide window (Supriya's `tide` rule, NOAA predictions from
`tools.tides`). The Planner used to drop it every time; now it plans it when a window fits.

Real data: Acadia's fake Conditions have sunrise 7:00 and sunset 16:55, so every hike must be
back by 15:55. The drive from Blackwoods (234674) to Bar Island is 34 minutes, and the hike
takes about 55 minutes for a moderate hiker.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from agents.planner import NoSafeHikes, TripPlanner
from agents.planner.planner import _single_trail_ok, safety_profile
from agents.safety import rules
from orchestrator import fakes
from tests.sahana.test_trip_planner import (
    TRAILS,
    conditions,
    hikes,
    profile,
    request,
    safety,
)
from tools import call_tool
from tools.tides import crossing_windows, fits_a_window

BAR = "acad-bar-island"
BLACKWOODS = 234674


def acadia(arrival, departure, prof=None):
    days = [arrival + timedelta(days=i) for i in range((departure - arrival).days + 1)]
    return request(
        prof or profile("moderate"),
        arrival=arrival,
        departure=departure,
        campground=BLACKWOODS,
        park="acad",
        conds=conditions(days, "acad"),
    )


def only_bar_island(name, args):
    """call_tool, except `list_trails` offers only Bar Island, so the test is about it alone."""
    out = call_tool(name, args)
    if name == "list_trails":
        out = [t for t in out if t["trail_id"] == BAR]
    return out


def planner(call=call_tool):
    return TripPlanner(call=call, clock=lambda: fakes.NOW)


def bar_hikes(plan):
    return [h for h in hikes(plan) if h.trail_id == BAR]


def test_the_demo_trip_plans_bar_island_inside_a_low_tide_window():
    """Dec 3-5, 2026 at Blackwoods: Bar Island is planned, out and back inside one window,
    and Safety's whole check passes."""
    req = acadia(date(2026, 12, 3), date(2026, 12, 5))
    plan = planner().plan(req)
    [hike] = bar_hikes(plan)
    window = fits_a_window(hike.start_time, hike.expected_return, BAR)
    assert window is not None, (hike.start_time, hike.expected_return)
    assert rules.tide(TRAILS[BAR], hike).passed
    assert safety(plan, req).status == "pass", safety(plan, req).flags


def test_bar_island_waits_for_the_window_to_open():
    """Dec 4: low tide 13:19, so the bar is safe 11:49 to 14:49. The usual 8:00 start (8:34
    at the trailhead) would miss it, so the hike starts when the window opens."""
    req = acadia(date(2026, 12, 3), date(2026, 12, 4))
    plan = planner(only_bar_island).plan(req)
    [day] = plan.days
    [hike] = day.hikes
    [window] = [w for w in crossing_windows(date(2026, 12, 4), BAR) if w.start.day == 4]
    assert day.date == date(2026, 12, 4)
    assert hike.start_time == window.start  # 11:49
    assert hike.expected_return <= window.end
    assert safety(plan, req).status == "pass", safety(plan, req).flags


def test_the_arrival_afternoon_misses_the_demo_day_window():
    """Dec 3 (demo day): low tide 12:19, safe 10:49 to 13:49. After the 12:30 check-in and
    the drive the hiker reaches the bar at 13:04 and would be back at 13:59, too late, and
    there's no later window before dark. So Bar Island isn't planned on Dec 3."""
    req = acadia(date(2026, 12, 3), date(2026, 12, 4))
    plan = planner(only_bar_island).plan(req)
    assert date(2026, 12, 3) not in {d.date for d in plan.days}


def test_bar_island_is_skipped_when_no_window_fits_before_dark():
    """Dec 9-10: the low tides are before sunrise (4:33, 5:11) and late afternoon (17:07,
    17:44). No window lets the hiker be back by 15:55, so Bar Island is never planned."""
    req = acadia(date(2026, 12, 9), date(2026, 12, 10))
    with pytest.raises(NoSafeHikes):
        planner(only_bar_island).plan(req)
    assert not bar_hikes(planner().plan(req))


def test_bar_island_is_skipped_without_tide_predictions_for_the_date():
    """The NOAA predictions run to the end of 2027. In 2028 the window is unknown, and an
    unknown window is never treated as safe."""
    day = date(2028, 6, 6)
    with pytest.raises(NoSafeHikes):
        planner(only_bar_island).plan(acadia(day, day + timedelta(days=1)))
    trail = TRAILS[BAR]
    cond = fakes.make_conditions(day, park="acad")
    prof = safety_profile(profile("moderate"))
    assert not _single_trail_ok(trail, day, cond, prof)
    june = date(2027, 6, 6)  # predicted: kept for `_fill` to try against the windows
    assert _single_trail_ok(trail, june, fakes.make_conditions(june, "acad"), prof)


def test_other_trails_still_get_the_quick_tide_check():
    """Only tidal trails wait for the hike's times; every other trail passes `tide` as before."""
    flat = TRAILS["acad-jordan-pond-path"]
    assert not flat.needs_low_tide
    assert rules.tide(flat).passed
