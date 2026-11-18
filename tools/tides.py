"""Low-tide crossing windows for tidal trails (Bar Island), from NOAA tide predictions.

Reads data/clean/tides_bar_harbor.csv (built by scripts/fetch_tides.py; no web call).
NPS: the Bar Island gravel bar is exposed for about 1.5 hours before and after low tide, and
missing it means waiting about 9 hours for the next crossing. So a hike is safe only if it
leaves AND comes back across the bar inside one window.

Safety (D5) and the Planner can import these functions directly:

    from tools.tides import crossing_windows, fits_a_window
    crossing_windows(date(2026, 12, 3))  # -> [TideWindow(low_tide=12:19, start=10:49, end=13:49)]
    fits_a_window(start_time, expected_return)  # -> the window it fits, or None

The window length comes from the trail's `tide_window_hours` in data/clean/trails.csv (1.5 for
Bar Island), so the number lives in one place. Give `trail_id` for another tidal trail.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache
from zoneinfo import ZoneInfo

from .trail_data import ROOT, ToolError, trail

TIDES_CSV = ROOT / "data" / "clean" / "tides_bar_harbor.csv"
TZ = ZoneInfo("America/New_York")
BAR_ISLAND = "acad-bar-island"


@dataclass(frozen=True)
class TideWindow:
    low_tide: datetime  # time of low tide (Bar Harbor local time, with offset)
    start: datetime  # first safe time to be on the bar
    end: datetime  # last safe time to be on the bar
    height_ft: float  # predicted low-tide height above MLLW
    source: str  # where the prediction came from
    fetched_at: str


@cache
def _lows() -> tuple[tuple[datetime, float, str, str], ...]:
    if not TIDES_CSV.exists():
        raise ToolError(
            "tide predictions are not built yet (run scripts/fetch_tides.py)"
        )
    with TIDES_CSV.open(encoding="utf-8") as f:
        return tuple(
            (
                datetime.fromisoformat(r["time"]),
                float(r["height_ft"]),
                r["source"],
                r["fetched_at"],
            )
            for r in csv.DictReader(f)
            if r["type"] == "low"
        )


def _covered(day: date) -> bool:
    lows = _lows()
    return bool(lows) and lows[0][0].date() <= day <= lows[-1][0].date()


def window_hours(trail_id: str = BAR_ISLAND) -> float:
    """Hours either side of low tide that the trail is passable (trails.csv `tide_window_hours`)."""
    row = trail(trail_id)
    if row.get("needs_low_tide") != "True" or not row.get("tide_window_hours"):
        raise ToolError(f"{trail_id} does not need a low tide")
    return float(row["tide_window_hours"])


def crossing_windows(day: date, trail_id: str = BAR_ISLAND) -> list[TideWindow]:
    """Every low-tide window that overlaps `day` (Bar Harbor local date), in time order.

    Raises ToolError for a date outside the downloaded predictions, so a missing window is
    never mistaken for "no safe time" or "safe any time".
    """
    if not _covered(day):
        raise ToolError(f"no tide predictions for {day} (run scripts/fetch_tides.py)")
    half = timedelta(hours=window_hours(trail_id))
    out = []
    for low, height, source, fetched_at in _lows():
        start, end = low - half, low + half
        if start.astimezone(TZ).date() <= day <= end.astimezone(TZ).date():
            out.append(TideWindow(low, start, end, height, source, fetched_at))
    return out


def fits_a_window(
    start_time: datetime, expected_return: datetime, trail_id: str = BAR_ISLAND
) -> TideWindow | None:
    """The window that holds the whole hike (out and back across the bar), or None.

    Cautious on purpose: the hike's full start-to-return time must fit, since the hiker crosses
    the bar on the way out and on the way back.
    """
    if start_time.tzinfo is None or expected_return.tzinfo is None:
        raise ToolError("start_time and expected_return must include a timezone")
    day = start_time.astimezone(TZ).date()
    for window in crossing_windows(day, trail_id):
        if window.start <= start_time and expected_return <= window.end:
            return window
    return None
