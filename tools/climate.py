"""Typical weather for a park and month (NOAA 1991-2020 climate normals). Issue #20.

For trips more than ~7 days away there is no NWS forecast yet, so Safety can run an early check
on typical weather for that month. This is NOT a forecast: it never goes into `Conditions`, and
once the real forecast exists (about 7 days before), the forecast is what counts.

Reads data/clean/climate_by_month.csv (built by scripts/fetch_climate.py; no web call):

    from tools.climate import typical_weather
    t = typical_weather("yose", 12)   # December in Yosemite Valley
    t.avg_high_f, t.avg_low_f, t.avg_precip_in, t.avg_wet_days, t.avg_days_90f, t.provenance

The numbers are from one station per park (Yosemite Valley at 4,018 ft, Acadia near park
headquarters at 470 ft). High trails and summits are colder and windier; `station_elev_ft` says
the height so a caller can say so.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cache

from schemas.base import Provenance

from .trail_data import ROOT, ToolError

CLIMATE_CSV = ROOT / "data" / "clean" / "climate_by_month.csv"


@dataclass(frozen=True)
class TypicalWeather:
    park_code: str
    month: int
    avg_high_f: float
    avg_low_f: float
    avg_precip_in: float  # average total for the month
    avg_wet_days: float  # average days with >= 0.10 in of rain or melted snow
    wet_days_years: int  # how many of the 30 years had complete data for that count
    avg_days_90f: float  # average days with a high of 90 F or more (Supriya, #74)
    days_90f_years: int
    period: str  # "1991-2020"
    station_name: str
    station_elev_ft: int
    provenance: Provenance


@cache
def _rows() -> dict[tuple[str, int], dict[str, str]]:
    if not CLIMATE_CSV.exists():
        raise ToolError("climate table is not built yet (run scripts/fetch_climate.py)")
    with CLIMATE_CSV.open(encoding="utf-8") as f:
        return {(r["park_code"], int(r["month"])): r for r in csv.DictReader(f)}


def typical_weather(park_code: str, month: int) -> TypicalWeather:
    """Average weather for a park in a month. Raises ToolError for an unknown park or month."""
    if not 1 <= month <= 12:
        raise ToolError(f"month must be 1-12, got {month}")
    row = _rows().get((park_code, month))
    if row is None:
        raise ToolError(f"unknown park_code: {park_code} (use 'yose' or 'acad')")
    fetched = datetime.strptime(row["fetched_at"], "%Y-%m-%d %H:%M UTC").replace(
        tzinfo=UTC
    )
    return TypicalWeather(
        park_code=park_code,
        month=month,
        avg_high_f=float(row["avg_high_f"]),
        avg_low_f=float(row["avg_low_f"]),
        avg_precip_in=float(row["avg_precip_in"]),
        avg_wet_days=float(row["avg_wet_days"]),
        wet_days_years=int(row["wet_days_years"]),
        avg_days_90f=float(row["avg_days_90f"]),
        days_90f_years=int(row["days_90f_years"]),
        period=row["period"],
        station_name=row["station_name"],
        station_elev_ft=int(row["station_elev_ft"]),
        provenance=Provenance(
            source=f"{row['source']}, station {row['station_id']}",
            fetched_at=fetched,
        ),
    )
