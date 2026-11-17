"""Reading our clean data files for the tools: trails, elevation profiles, campgrounds.

Everything here is read from files in data/ (no network), cached after the first read.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime
from functools import cache
from pathlib import Path

from .models import AccessExtra

ROOT = Path(__file__).resolve().parents[1]
TRAILS_CSV = ROOT / "data" / "clean" / "trails.csv"
USGS_DIR = ROOT / "data" / "raw" / "usgs"
NO_HAZARDS = "none listed by NPS"  # what trails.csv says when NPS lists no hazards
FT_PER_M = 3.28084


class ToolError(ValueError):
    """A plain, specific error for the caller (e.g. an unknown trail ID). Never guessed around."""


@cache
def trails() -> dict[str, dict[str, str]]:
    with TRAILS_CSV.open(encoding="utf-8") as f:
        return {r["trail_id"]: r for r in csv.DictReader(f)}


def trail(trail_id: str) -> dict[str, str]:
    row = trails().get(trail_id)
    if row is None:
        raise ToolError(f"unknown trail_id: {trail_id}")
    return row


@cache
def profile(trail_id: str) -> tuple[tuple[float, float], ...]:
    """The trail's one-way elevation profile: (distance_m, elevation_m) every ~30 m (USGS 3DEP)."""
    path = USGS_DIR / f"{trail_id}.json"
    if not path.exists():
        raise ToolError(f"no elevation profile for {trail_id}")
    points = json.loads(path.read_text(encoding="utf-8"))["data"]
    return tuple((p["distance_m"], p["elevation_ft"] / FT_PER_M) for p in points)


def months(text: str) -> frozenset[int]:
    return frozenset(int(m) for m in text.split(";") if m.strip())


def split_list(text: str, sep: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in text.split(sep) if p.strip())


def number(text: str) -> float:
    return float(text) if text.strip() else 0.0


def access_extra(row: dict[str, str], month: int) -> AccessExtra:
    """Extra walking to reach the trailhead in this month (e.g. Mariposa Grove in winter)."""
    if month in months(row["access_extra_months"]):
        return AccessExtra(
            miles=number(row["access_extra_miles"]),
            gain_ft=round(number(row["access_extra_gain_ft"])),
        )
    return AccessExtra(miles=0.0, gain_ft=0)


def is_open(row: dict[str, str], month: int) -> bool:
    """Same rule as Safety's `season` check: usual AND possible closure months count as closed."""
    return month not in months(row["closed_months"]) | months(row["uncertain_months"])


def require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ToolError(f"{name} must include a timezone (e.g. -07:00)")
