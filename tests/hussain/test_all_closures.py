"""Every announced campground closure, not only the next one (Sahana, #88). Offline."""

from datetime import date
from pathlib import Path

import pytest
from build_campground_tables import (
    CLOSURE_COLUMNS,
    closure_rows,
    read_closures,
    write_closures,
)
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
                        ),  # ended in the last year: kept (#108)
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
        ("Last year", "2026-10-22", 193),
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
    # Whatever NPS lists this week: every row in the real file is a Closure on its first day.
    # (Not pinned to dates, so a weekly refresh can't break it.)
    rows = read_closures(closures.CAMPGROUND_CLOSURES_CSV)
    assert rows, "the closures file is empty"
    for r in rows:
        on_start = closures.campground_closures(
            r["park_code"], date.fromisoformat(r["starts_on"])
        )
        assert any(
            c.campground_id == int(r["campground_id"])
            and c.status.startswith(r["closure_name"])
            for c in on_start
        ), r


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


# ---------- ended closures stay for a year (#108) ----------

NORTH_PINES_WINTER = {
    "campground_id": "232449",
    "name": "North Pines",
    "park_code": "yose",
    "closure_name": "Seasonal Winter Closure",
    "starts_on": "2026-10-26",
    "ends_on": "2027-04-21",
    "days": "178",
    "source_url": "nps yose (Nov 18, 2026)",
    "fetched_at": "2026-11-18 16:12 UTC",
}


def _meta(day: str) -> dict:
    return {
        p: {"source": f"nps {p}", "fetched_at": f"{day} 08:00 UTC"}
        for p in ("yose", "acad")
    }


def test_an_ended_winter_closure_is_carried_over_when_nps_drops_it() -> None:
    # June 2027: the winter has ended and NPS no longer lists it, nothing new is announced.
    rows = closure_rows({}, _meta("2027-06-01"), [NORTH_PINES_WINTER])
    assert [(r["name"], r["starts_on"], r["ends_on"]) for r in rows] == [
        ("North Pines", "2026-10-26", "2027-04-21")
    ]
    assert rows[0]["source_url"] == "nps yose (Nov 18, 2026)"  # its original provenance


def test_closures_older_than_a_year_and_withdrawn_ones_are_dropped() -> None:
    long_ago = closure_rows({}, _meta("2028-05-01"), [NORTH_PINES_WINTER])
    assert long_ago == []  # ended more than 365 days before the download
    future = {**NORTH_PINES_WINTER, "starts_on": "2027-10-26", "ends_on": "2028-04-21"}
    assert closure_rows({}, _meta("2027-06-01"), [future]) == []  # not ended: withdrawn


def test_intake_keeps_next_winter_unknown_after_the_season_ends() -> None:
    # The gap from #108: with the ended winter kept, Dec 2027 is "unknown", never "open".
    from dataclasses import fields

    from agents.intake.data import Campground, campgrounds

    if "closures" not in {f.name for f in fields(Campground)}:
        pytest.skip("needs Sahana's #108 (Intake reads campground_closures.csv)")

    np = campgrounds()[232449]
    after = Campground(
        **{
            **np.__dict__,
            "closed_from": None,
            "closed_to": None,
            "closures": ((date(2026, 10, 26), date(2027, 4, 21)),),
        }
    )
    assert after.season_on(date(2027, 6, 1)) == "open"
    assert after.season_on(date(2027, 12, 10)) == "unknown"
