"""Driving times to trailheads, read from data/clean/driving_times.csv (no network).

The table is built by scripts/build_driving_times.py from OpenRouteService (driving-car), with an
OSRM fallback for the Glacier Point Road trailheads. Each row keeps its own source and time.
"""

from __future__ import annotations

import csv
from functools import cache

from .trail_data import ROOT, ToolError

DRIVING_CSV = ROOT / "data" / "clean" / "driving_times.csv"


@cache
def _table() -> dict[tuple[str, str], dict[str, str]]:
    if not DRIVING_CSV.exists():
        raise ToolError(
            "driving times are not built yet (run scripts/build_driving_times.py)"
        )
    with DRIVING_CSV.open(encoding="utf-8") as f:
        return {(r["from_id"], r["to_trail_id"]): r for r in csv.DictReader(f)}


def lookup(from_id: str, to_trail_id: str) -> dict[str, str]:
    """The row for one leg; from_id is a campground ID or a trail ID (its trailhead)."""
    row = _table().get((from_id, to_trail_id))
    if row is None:
        raise ToolError(f"no driving time from {from_id} to {to_trail_id}")
    return row
