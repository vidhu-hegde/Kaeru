"""Typical weather by month (issue #20) against the NOAA 1991-2020 normals. Offline."""

import csv
from pathlib import Path

import pytest

from tools.climate import typical_weather
from tools.trail_data import ToolError

ROOT = Path(__file__).resolve().parents[2]
ROWS = list(
    csv.DictReader(
        (ROOT / "data" / "clean" / "climate_by_month.csv").open(encoding="utf-8")
    )
)


def test_every_park_has_all_twelve_months_with_sources() -> None:
    assert sorted((r["park_code"], int(r["month"])) for r in ROWS) == [
        (p, m) for p in ("acad", "yose") for m in range(1, 13)
    ]
    for r in ROWS:
        assert float(r["avg_low_f"]) < float(r["avg_high_f"])
        assert float(r["avg_precip_in"]) >= 0
        assert 0 <= float(r["avg_wet_days"]) <= 31
        assert 15 <= int(r["wet_days_years"]) <= 30  # most of the 30 years complete
        assert 0 <= float(r["avg_days_90f"]) <= 31
        assert 15 <= int(r["days_90f_years"]) <= 30
        assert r["period"] == "1991-2020"
        assert r["source"] and r["fetched_at"]


def test_known_noaa_normals() -> None:
    # NOAA 1991-2020 normals (ACIS, checked 2026-11-18):
    # Yosemite Park HQ July 89.2 / 57.4 F, 0.29 in; Acadia NP January 32.5 / 15.1 F, 4.48 in.
    july = typical_weather("yose", 7)
    assert (july.avg_high_f, july.avg_low_f, july.avg_precip_in) == (89.2, 57.4, 0.29)
    jan = typical_weather("acad", 1)
    assert (jan.avg_high_f, jan.avg_low_f, jan.avg_precip_in) == (32.5, 15.1, 4.48)
    assert july.station_elev_ft == 4018 and jan.station_elev_ft == 470


def test_seasons_look_right() -> None:
    # Yosemite: wet winters, very dry summers. Acadia: rain all year.
    yose_wet = [typical_weather("yose", m).avg_wet_days for m in range(1, 13)]
    assert max(yose_wet[5:8]) < 2 < min(yose_wet[0:3])
    assert all(typical_weather("acad", m).avg_wet_days >= 5 for m in range(1, 13))
    # The demo month: December is cold in both parks.
    assert typical_weather("yose", 12).avg_low_f < 32
    assert typical_weather("acad", 12).avg_high_f < 40


def test_provenance_says_where_the_numbers_came_from() -> None:
    t = typical_weather("yose", 12)
    assert "NOAA 1991-2020 climate normals" in t.provenance.source
    assert "USC00049855" in t.provenance.source
    assert t.provenance.fetched_at.tzinfo is not None


def test_bad_input_is_a_plain_error() -> None:
    with pytest.raises(ToolError, match="month must be 1-12"):
        typical_weather("yose", 13)
    with pytest.raises(ToolError, match="unknown park_code"):
        typical_weather("glac", 6)


def test_hot_days_show_what_the_average_high_hides() -> None:
    # Supriya on #74: Yosemite's July average high is 89.2 F, just under the heat line, yet about
    # two weeks of July days reach 90 F. Acadia rarely does.
    july = typical_weather("yose", 7)
    assert july.avg_high_f < 90 and july.avg_days_90f >= 10
    assert typical_weather("yose", 12).avg_days_90f == 0
    assert all(typical_weather("acad", m).avg_days_90f < 3 for m in range(1, 13))
