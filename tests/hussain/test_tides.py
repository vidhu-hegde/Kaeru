"""Bar Island tide windows (Supriya's D5) against NOAA's published predictions. Offline."""

import csv
import itertools
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from tools.tides import crossing_windows, fits_a_window, window_hours
from tools.trail_data import ToolError

ROOT = Path(__file__).resolve().parents[2]
TZ = ZoneInfo("America/New_York")
TIDES = list(
    csv.DictReader(
        (ROOT / "data" / "clean" / "tides_bar_harbor.csv").open(encoding="utf-8")
    )
)


def test_demo_day_low_tide_matches_noaa() -> None:
    # NOAA 8413320 predictions for 2026-12-03 (hilo, MLLW, local time): low tide 12:19, 0.688 ft.
    noon = [w for w in crossing_windows(date(2026, 12, 3)) if w.low_tide.hour == 12]
    assert len(noon) == 1
    w = noon[0]
    assert w.low_tide == datetime(2026, 12, 3, 12, 19, tzinfo=TZ)
    assert w.height_ft == pytest.approx(0.69, abs=0.01)
    assert (w.start, w.end) == (
        datetime(2026, 12, 3, 10, 49, tzinfo=TZ),
        datetime(2026, 12, 3, 13, 49, tzinfo=TZ),
    )


def test_table_covers_nov_2026_to_dec_2027_and_alternates() -> None:
    times = [datetime.fromisoformat(r["time"]) for r in TIDES]
    assert times[0].date() <= date(2026, 11, 1) + timedelta(days=1)
    assert times[-1].date() >= date(2027, 12, 30)
    assert times == sorted(times)
    # Semidiurnal tides: about 4 a day, and high and low take turns.
    days = (times[-1].date() - times[0].date()).days + 1
    assert 3.7 <= len(TIDES) / days <= 4.0
    assert all(a["type"] != b["type"] for a, b in itertools.pairwise(TIDES))


def test_lows_are_low_and_highs_are_high() -> None:
    for r in TIDES:
        h = float(r["height_ft"])
        assert (h < 4.0) if r["type"] == "low" else (h > 6.0), r


def test_daylight_saving_time_offsets_are_right() -> None:
    by_day = {r["time"][:10]: r["time"] for r in TIDES}
    assert by_day["2026-12-03"].endswith("-05:00")  # EST
    assert by_day["2027-07-04"].endswith("-04:00")  # EDT


def test_a_hike_must_fit_inside_one_window() -> None:
    start = datetime(2026, 12, 3, 11, 0, tzinfo=TZ)
    assert fits_a_window(start, start + timedelta(minutes=50)) is not None
    # Starts inside the window but would come back after it closes (13:49): stranded.
    late = datetime(2026, 12, 3, 13, 0, tzinfo=TZ)
    assert fits_a_window(late, late + timedelta(minutes=50)) is None
    # Starts before the bar is exposed (10:49).
    early = datetime(2026, 12, 3, 10, 30, tzinfo=TZ)
    assert fits_a_window(early, early + timedelta(minutes=50)) is None


def test_other_time_zones_are_handled() -> None:
    # 16:00 UTC is 11:00 in Bar Harbor on Dec 3: inside the 10:49-13:49 window.
    start = datetime.fromisoformat("2026-12-03T16:00:00+00:00")
    assert fits_a_window(start, start + timedelta(minutes=50)) is not None


def test_dates_without_predictions_fail_plainly() -> None:
    with pytest.raises(ToolError, match="no tide predictions"):
        crossing_windows(date(2030, 6, 1))


def test_naive_times_are_rejected() -> None:
    with pytest.raises(ToolError, match="timezone"):
        fits_a_window(datetime(2026, 12, 3, 11), datetime(2026, 12, 3, 12))


def test_only_bar_island_needs_low_tide() -> None:
    rows = list(
        csv.DictReader((ROOT / "data" / "clean" / "trails.csv").open(encoding="utf-8"))
    )
    tidal = {
        r["trail_id"]: r["tide_window_hours"]
        for r in rows
        if r["needs_low_tide"] == "True"
    }
    assert tidal == {"acad-bar-island": "1.5"}


def test_window_length_comes_from_trails_csv() -> None:
    # Sahana and Vidhatri on #55: the 1.5 hours lives in one place, the trail's row.
    assert window_hours("acad-bar-island") == 1.5
    w = crossing_windows(date(2026, 12, 3))[0]
    assert w.end - w.start == timedelta(hours=3)
    with pytest.raises(ToolError, match="does not need a low tide"):
        crossing_windows(date(2026, 12, 3), trail_id="acad-beehive")


def test_night_windows_are_returned_so_daylight_must_still_be_checked() -> None:
    # Vidhatri on #55: a night window exists on Dec 3; tide alone doesn't make a hike safe.
    windows = crossing_windows(date(2026, 12, 3))
    night = [w for w in windows if w.start.hour >= 20 or w.end.hour < 6]
    assert len(night) == 2  # 22:13 (Dec 2) to 01:13, and 23:11 to 02:11 (Dec 4)
    late = night[-1]
    assert fits_a_window(late.start, late.start + timedelta(minutes=50)) == late
