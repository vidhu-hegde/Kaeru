"""The NPS floor on planned hike times (Supriya's choice on #82). Offline."""

from datetime import datetime
from zoneinfo import ZoneInfo

from tools import real
from tools.trail_data import trails

TZ = {"yose": ZoneInfo("America/Los_Angeles"), "acad": ZoneInfo("America/New_York")}


def _plan(trail_id: str, month: int, pace: float = 1.0):
    park = trails()[trail_id]["park_code"]
    start = datetime(2027, month, 14, 9, 0, tzinfo=TZ[park])
    return real.hike_times(trail_id, start, pace)


def test_planned_time_is_never_shorter_than_nps() -> None:
    for trail_id, floor in real.nps_min_minutes().items():
        for pace in (0.5, 0.8, 1.0):  # fast hikers too: never below the NPS time
            out = _plan(trail_id, 7, pace)
            assert out.est_duration_minutes >= floor, (trail_id, pace)


def test_grizzly_giant_is_no_longer_planned_too_fast() -> None:
    out = _plan("yose-grizzly-giant", 7)
    assert out.est_duration_minutes == 90  # NPS 1.5-2 h; Tobler alone said 70 min
    assert (
        out.provenance.source
        == "mcp:hike_times (Tobler, raised to the NPS minimum time)"
    )
    assert out.moving_minutes + out.rest_minutes < out.est_duration_minutes
    slow = _plan("yose-grizzly-giant", 7, 1.25)
    assert slow.est_duration_minutes >= 90 * 1.25  # a slower hiker's floor grows


def test_the_floor_adds_the_winter_walk_on_top() -> None:
    # NPS times are trailhead to trailhead; in winter the Mariposa Grove road is closed.
    winter = _plan("yose-grizzly-giant", 1)
    assert winter.access_extra_included
    assert winter.est_duration_minutes > 90 + 60


def test_tobler_answers_are_unchanged_when_already_slow_enough() -> None:
    out = _plan("acad-beehive", 7)  # NPS 1-3 h; Tobler gives more than 1 h
    assert out.provenance.source == "mcp:hike_times (Tobler)"
    no_nps_time = _plan("yose-cooks-meadow", 7)  # no NPS time: no floor
    assert no_nps_time.provenance.source == "mcp:hike_times (Tobler)"


def test_turnaround_moves_with_a_raised_time() -> None:
    out = _plan("yose-mist-vernal", 7)  # out and back, raised by the floor
    half = (out.expected_return - out.start_time) / 2
    assert out.start_time < out.turnaround_time < out.expected_return
    assert abs((out.turnaround_time - out.start_time) - half).total_seconds() < 30 * 60
