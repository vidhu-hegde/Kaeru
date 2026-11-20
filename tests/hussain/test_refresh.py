"""Weekly data refresh (scripts/refresh_data.py) and moving peak dates (#29). Offline."""

import csv
from datetime import date
from pathlib import Path

from build_campground_tables import peak_year, rule_date
from refresh_data import compare, report, suspicious

ROOT = Path(__file__).resolve().parents[2]


def site(cid: str, cg: str = "232447", **values: str) -> dict[str, str]:
    row = {
        "campsite_id": cid,
        "campground_id": cg,
        "site_name": "011",
        "max_people": "6",
        "reservable": "True",
        "site_type": "STANDARD NONELECTRIC",
        "shade": "Yes",
        "fetched_at": "2026-11-10 23:08 UTC",
    }
    return row | values


def test_compare_finds_added_removed_and_changed_rows() -> None:
    old = {"1": site("1"), "2": site("2"), "3": site("3")}
    new = {
        "1": site(
            "1", fetched_at="2026-11-24 08:00 UTC"
        ),  # only the download time changed
        "2": site("2", site_name="011A"),
        "4": site("4"),
    }
    added, removed, changed = compare(old, new)
    assert added == ["4"] and removed == ["3"]
    assert changed == {"2": {"site_name": ("011", "011A")}}  # fetched_at is ignored


def test_report_flags_renamed_sites_and_group_size_first() -> None:
    old = {"1": site("1"), "2": site("2"), "3": site("3")}
    new = {
        "1": site("1", shade="No"),
        "2": site("2", site_name="B010 20FT", max_people="8"),
        "3": site("3"),
    }
    nothing = ([], [], {})
    text, changed = report(
        "2026-11-24 08:00 UTC", nothing, compare(old, new), nothing, old, new
    )
    assert changed
    first = text.index("## Check first")
    assert "| 2 | 232447 | site_name | 011 | B010 20FT |" in text
    assert "| 2 | 232447 | max_people | 6 | 8 |" in text
    assert text.index("## Other campsite changes") > first  # shade comes later
    assert "| 1 | shade | Yes | No |" in text


def test_report_says_nothing_changed() -> None:
    rows = {"1": site("1")}
    nothing = ([], [], {})
    text, changed = report("now", nothing, compare(rows, rows), nothing, rows, rows)
    assert not changed and "**Nothing changed.**" in text


def test_a_broken_download_is_caught() -> None:
    old = {str(i): site(str(i)) for i in range(100)}
    assert suspicious(old, old) == []
    assert (
        suspicious(old, {k: v for k, v in old.items() if int(k) < 95}) == []
    )  # 5% gone
    many_gone = {k: v for k, v in old.items() if int(k) < 80}  # 20% gone
    assert suspicious(old, many_gone) == ["campground 232447: 100 sites before, 80 now"]
    assert suspicious(old, {}) == ["campground 232447: 100 sites before, 0 now"]


def test_peak_year_moves_forward_after_the_season_ends() -> None:
    yose = {"start": "05-01", "end": "09-15"}
    acad = {"start": "friday_before_memorial_day", "end": "columbus_day"}
    assert peak_year(yose, date(2026, 11, 18)) == 2027  # 2026 season is over
    assert peak_year(yose, date(2027, 9, 15)) == 2027  # last day still counts
    assert peak_year(yose, date(2027, 9, 16)) == 2028
    assert peak_year(acad, date(2027, 10, 11)) == 2027  # Columbus Day 2027
    assert peak_year(acad, date(2027, 10, 12)) == 2028
    # Memorial Day 2028 is May 29, so the Friday before is May 26; Columbus Day is Oct 9.
    assert rule_date("friday_before_memorial_day", 2028) == date(2028, 5, 26)
    assert rule_date("columbus_day", 2028) == date(2028, 10, 9)


def test_peak_seasons_table_has_this_season_and_the_next() -> None:
    with (ROOT / "data" / "clean" / "peak_seasons.csv").open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert [(r["park_code"], r["year"]) for r in rows] == [
        ("acad", "2027"),
        ("acad", "2028"),
        ("yose", "2027"),
        ("yose", "2028"),
    ]
    assert {r["peak_start"] for r in rows if r["park_code"] == "yose"} == {
        "2027-05-01",
        "2028-05-01",
    }
    assert all(r["source"] and r["checked_on"] for r in rows)


def test_unchanged_rows_keep_their_fetch_time(tmp_path: Path) -> None:
    # Francesca on #75: a refresh that changes nothing should not rewrite all 841 rows.
    from build_campground_tables import keep_unchanged_fetch_times, write_csv

    old = [site("1"), site("2")]
    write_csv(tmp_path / "campsites.csv", old)
    new = [
        site("1", fetched_at="2026-11-24 08:00 UTC"),
        site("2", max_people="8", fetched_at="2026-11-24 08:00 UTC"),
        site("3", fetched_at="2026-11-24 08:00 UTC"),
    ]
    keep_unchanged_fetch_times(new, tmp_path / "campsites.csv")
    assert [r["fetched_at"] for r in new] == [
        "2026-11-10 23:08 UTC",  # same values: old time kept
        "2026-11-24 08:00 UTC",  # changed
        "2026-11-24 08:00 UTC",  # new site
    ]


def test_report_says_how_to_reload_the_database() -> None:
    # Rodrigo on #75: Postgres only loads data/clean on a fresh volume.
    rows = {"1": site("1")}
    changed = {"1": site("1", shade="No")}
    nothing = ([], [], {})
    text, _ = report("now", nothing, compare(rows, changed), nothing, rows, changed)
    assert "docker compose down -v" in text
