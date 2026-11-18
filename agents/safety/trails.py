"""Trail facts the safety rules need, read from data/clean/trails.csv (Hussain's table)."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRAILS_CSV = ROOT / "data" / "clean" / "trails.csv"


@dataclass(frozen=True)
class Trail:
    trail_id: str
    name: str
    park_code: str
    distance_miles: float
    elevation_gain_ft: float
    max_elevation_ft: float
    technical: bool
    cliff_exposure: bool
    storm_exposure: bool
    closed_months: frozenset[int] = frozenset()
    uncertain_months: frozenset[int] = frozenset()
    icy_months: frozenset[int] = frozenset()
    access_extra_months: frozenset[int] = frozenset()
    access_extra_miles: float = 0.0
    access_extra_gain_ft: float = 0.0
    # Tidal crossing (Bar Island): only safe this many hours either side of low tide (D5).
    needs_low_tide: bool = False
    tide_window_hours: float = 0.0

    def miles_and_gain(self, month: int) -> tuple[float, float]:
        """Distance and climb for a hike in this month, including any extra walk to the trailhead."""
        if month in self.access_extra_months:
            return (
                self.distance_miles + self.access_extra_miles,
                self.elevation_gain_ft + self.access_extra_gain_ft,
            )
        return self.distance_miles, self.elevation_gain_ft


def difficulty_score(miles: float, gain_ft: float) -> float:
    """NPS Shenandoah hiking difficulty: sqrt(2 x climb in feet x miles)."""
    return math.sqrt(2 * gain_ft * miles)


def _months(text: str) -> frozenset[int]:
    return frozenset(int(m) for m in text.split(";") if m.strip())


def _bool(text: str) -> bool:
    if text not in ("True", "False"):
        raise ValueError(f"expected True or False, got {text!r}")
    return text == "True"


def _float(text: str) -> float:
    return float(text) if text.strip() else 0.0


def load_trails(path: Path = TRAILS_CSV) -> dict[str, Trail]:
    """Read trails.csv into {trail_id: Trail}. Fails loudly if a needed column is missing."""
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    return {
        r["trail_id"]: Trail(
            trail_id=r["trail_id"],
            name=r["name"],
            park_code=r["park_code"],
            distance_miles=float(r["distance_miles"]),
            elevation_gain_ft=float(r["elevation_gain_ft"]),
            max_elevation_ft=float(r["max_elevation_ft"]),
            technical=_bool(r["technical"]),
            cliff_exposure=_bool(r["cliff_exposure"]),
            storm_exposure=_bool(r["storm_exposure"]),
            closed_months=_months(r["closed_months"]),
            uncertain_months=_months(r["uncertain_months"]),
            icy_months=_months(r["icy_months"]),
            access_extra_months=_months(r["access_extra_months"]),
            access_extra_miles=_float(r["access_extra_miles"]),
            access_extra_gain_ft=_float(r["access_extra_gain_ft"]),
            needs_low_tide=_bool(r["needs_low_tide"]),
            tide_window_hours=_float(r["tide_window_hours"]),
        )
        for r in rows
    }
