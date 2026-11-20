"""Every announced campground closure, not only the next one (Sahana, #88). Offline."""

from datetime import date
from pathlib import Path

import pytest
from build_campground_tables import CLOSURE_COLUMNS, closure_rows, write_closures
from refresh_data import closures_section

from tools import closures

META = {
    "yose": {"source": "nps yose", "fetched_at": "2027-09-01 08:00 UTC"},
    "acad": {"source": "nps acad", "fetched_at": "2027-09-01 08:00 UTC"},
}


def _closed(name: str, start: str, end: str) -> dict:
    return {
        "name": name,
        "startDate": start,
        "endDate": end,
        "exceptionHours": {"monday": "Closed", "tuesday": "Closed"},
    }


def test_a_storm_closure_no_longer_hides_the_winter_season() -> None:
    # The case from #88: a short storm closure announced before the winter season.
    nps = {
        232508: {
            "operatingHours": [
                {
                    "exceptions": [
                        _closed("Off Season", "2027-10-20", "2028-05-01"),
                        _closed("September Storm Closure", "2027-09-10", "2027-09-12"),
                        _closed(
                            "Last year", "2026-10-22", "2027-05-02"
                        ),  # ended: left out
                        {
                            "name": "Short hours",
                            "startDate": "2027-09-20",
                            "endDate": "2027-09-21",
                            "exceptionHours": {"monday": "8:00AM - 4:00PM"},
                        },  # not a full closure: left out
                    ]
                }
            ]
        }
    }
    rows = closure_rows(nps, META)
    assert [(r["closure_name"], r["starts_on"], r["days"]) for r in rows] == [
        ("September Storm Closure", "2027-09-10", 3),
        ("Off Season", "2027-10-20", 195),
    ]
    assert all(r["source_url"] == "nps acad" and r["fetched_at"] for r in rows)


def test_header_is_written_even_with_no_closures(tmp_path: Path) -> None:
    write_closures(tmp_path / "c.csv", [])
    assert (tmp_path / "c.csv").read_text(encoding="utf-8").strip() == ",".join(
        CLOSURE_COLUMNS
    )


def test_conditions_sees_every_closure_on_the_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows = [
        {
            "campground_id": 232508,
            "name": "Blackwoods",
            "park_code": "acad",
            "closure_name": name,
            "starts_on": start,
            "ends_on": end,
            "days": "",
            "source_url": "nps acad",
            "fetched_at": "2027-09-01 08:00 UTC",
        }
        for name, start, end in (
            ("September Storm Closure", "2027-09-10", "2027-09-12"),
            ("Off Season", "2027-10-20", "2028-05-01"),
        )
    ]
    write_closures(tmp_path / "c.csv", rows)
    monkeypatch.setattr(closures, "CAMPGROUND_CLOSURES_CSV", tmp_path / "c.csv")
    storm = closures.campground_closures("acad", date(2027, 9, 11))
    winter = closures.campground_closures("acad", date(2027, 12, 3))
    assert [c.status for c in storm] == [
        "September Storm Closure (2027-09-10 to 2027-09-12)"
    ]
    assert [c.ends_on for c in winter] == [date(2028, 5, 1)]  # not "open"
    assert closures.campground_closures("acad", date(2027, 9, 30)) == []
    assert "campground_closures.csv" in winter[0].provenance.source


def test_real_data_has_one_row_per_announced_closure() -> None:
    upper = closures.campground_closures("yose", date(2026, 11, 19))
    assert {c.name for c in upper} == {"Upper Pines", "North Pines"}
    assert any(c.status.startswith("November Storm Closure") for c in upper)


def test_refresh_reports_announced_and_ended_closures() -> None:
    old = {
        "Blackwoods 2026-10-22": {
            "closure_name": "Off Season",
            "starts_on": "2026-10-22",
            "ends_on": "2027-05-02",
        }
    }
    new = {
        "Blackwoods 2027-09-10": {
            "closure_name": "September Storm Closure",
            "starts_on": "2027-09-10",
            "ends_on": "2027-09-12",
        }
    }
    text, changed = closures_section(old, new)
    assert changed
    assert (
        "| Blackwoods 2027-09-10 | announced | September Storm Closure: 2027-09-10 to 2027-09-12 |"
        in text
    )
    assert "| Blackwoods 2026-10-22 | gone (ended or withdrawn) | Off Season |" in text
    assert closures_section(old, old) == ("", False)
