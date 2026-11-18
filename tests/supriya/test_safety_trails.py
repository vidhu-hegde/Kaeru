"""Reading trails.csv into the safety Trail records."""

from __future__ import annotations

from pathlib import Path

import pytest

from agents.safety.trails import TRAILS_CSV, load_trails

HEADER = (
    "trail_id,name,park_code,distance_miles,elevation_gain_ft,max_elevation_ft,technical,"
    "cliff_exposure,storm_exposure,closed_months,uncertain_months,icy_months,"
    "access_extra_months,access_extra_miles,access_extra_gain_ft,needs_low_tide,"
    "tide_window_hours\n"
)


def test_reads_months_flags_and_blanks(tmp_path: Path) -> None:
    f = tmp_path / "trails.csv"
    f.write_text(
        HEADER
        + "yose-x,X,yose,1.87,322,5948,False,False,True,1;2;12,5;11,,1;12,4.0,500,False,\n"
        + "acad-y,Y,acad,1.0,50,40,True,True,False,,,,,,,True,1.5\n",
        encoding="utf-8",
    )
    trails = load_trails(f)
    x, y = trails["yose-x"], trails["acad-y"]
    assert x.storm_exposure and not x.cliff_exposure and not x.technical
    assert x.closed_months == {1, 2, 12} and x.uncertain_months == {5, 11}
    assert x.icy_months == frozenset()
    assert x.miles_and_gain(12) == (5.87, 822) and x.miles_and_gain(7) == (1.87, 322)
    assert y.technical and y.access_extra_miles == 0.0
    assert y.needs_low_tide and y.tide_window_hours == 1.5
    assert not x.needs_low_tide and x.tide_window_hours == 0.0


def test_bad_boolean_fails_loudly(tmp_path: Path) -> None:
    f = tmp_path / "trails.csv"
    f.write_text(
        HEADER + "a,A,yose,1,1,1,yes,False,False,,,,,,,False,\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="True or False"):
        load_trails(f)


@pytest.mark.skipif(not TRAILS_CSV.exists(), reason="trails.csv not on this branch yet")
def test_real_trails_file_loads() -> None:
    trails = load_trails()
    assert len(trails) == 30
    assert {t for t, v in trails.items() if v.technical} == {
        "acad-beehive",
        "acad-precipice",
    }
