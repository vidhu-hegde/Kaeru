"""Checks on the committed data files that other workstreams read. Offline."""

import csv
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CLEAN = ROOT / "data" / "clean"
OUR_CAMPGROUNDS = {"232447", "232449", "232508", "234674"}
TRAIL_ID = re.compile(r"^(yose|acad)-[a-z0-9-]+$")


def read_csv(name: str) -> list[dict[str, str]]:
    with (CLEAN / name).open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


# ---------- campgrounds and campsites ----------


def test_campgrounds_are_our_four_with_booking_links() -> None:
    rows = read_csv("campgrounds.csv")
    assert {r["campground_id"] for r in rows} == OUR_CAMPGROUNDS
    for r in rows:
        assert (
            r["booking_url"]
            == f"https://www.recreation.gov/camping/campgrounds/{r['campground_id']}"
        )
        assert int(r["stay_limit_peak_nights"]) > 0
        assert int(r["stay_limit_year_nights"]) == 30


def test_every_campground_value_has_a_source() -> None:
    campground_fields = set(read_csv("campgrounds.csv")[0])
    sources = read_csv("sources.csv")
    for cg in OUR_CAMPGROUNDS:
        covered = {s["field"] for s in sources if s["record_id"] == cg}
        assert covered == campground_fields, (
            f"{cg} is missing sources for {campground_fields - covered}"
        )
    assert all(s["source"] for s in sources)


def test_campsites_are_unique_and_never_at_zero_zero() -> None:
    rows = read_csv("campsites.csv")
    assert len({r["campsite_id"] for r in rows}) == len(rows)
    assert {r["campground_id"] for r in rows} == OUR_CAMPGROUNDS
    assert not [
        r
        for r in rows
        if r["latitude"] in ("0", "0.0") or r["longitude"] in ("0", "0.0")
    ]
    assert all(r["fetched_at"] for r in rows)


# ---------- trails ----------

TRAILS_CSV = CLEAN / "trails.csv"
needs_trails = pytest.mark.skipif(
    not TRAILS_CSV.exists(), reason="trails.csv not built yet"
)


@needs_trails
def test_thirty_trails_fifteen_per_park() -> None:
    rows = read_csv("trails.csv")
    assert len(rows) == 30
    assert sum(r["park_code"] == "yose" for r in rows) == 15
    assert sum(r["park_code"] == "acad" for r in rows) == 15


@needs_trails
def test_trail_ids_are_unique_and_follow_the_pattern() -> None:
    ids = [r["trail_id"] for r in read_csv("trails.csv")]
    assert len(set(ids)) == len(ids)
    bad = [
        i for i in ids if not TRAIL_ID.match(i) or not i.startswith(("yose-", "acad-"))
    ]
    assert not bad
    for r in read_csv("trails.csv"):
        assert r["trail_id"].startswith(r["park_code"] + "-")


@needs_trails
def test_trail_numbers_are_sensible() -> None:
    for r in read_csv("trails.csv"):
        assert 0 < float(r["distance_miles"]) < 15, r["trail_id"]
        assert 0 <= int(r["elevation_gain_ft"]) < 5000, r["trail_id"]
        assert int(r["max_elevation_ft"]) >= int(r["trailhead_elevation_ft"]), r[
            "trail_id"
        ]
        assert r["difficulty"] in {"easy", "moderate", "hard"}
        assert r["source"] and r["fetched_at"]


@needs_trails
def test_ladder_trails_are_rated_hard() -> None:
    rows = {r["trail_id"]: r for r in read_csv("trails.csv")}
    for tid in ("acad-beehive", "acad-precipice"):
        assert rows[tid]["technical"] == "True"
        assert rows[tid]["difficulty"] == "hard"


@needs_trails
def test_route_lines_match_the_trail_list() -> None:
    geo = json.loads((CLEAN / "trails.geojson").read_text(encoding="utf-8"))
    ids = {f["properties"]["trail_id"] for f in geo["features"]}
    assert ids == {r["trail_id"] for r in read_csv("trails.csv")}
    for f in geo["features"]:
        assert len(f["geometry"]["coordinates"]) >= 2


@needs_trails
def test_seasons_are_month_lists_and_demo_day_closures_hold() -> None:
    rows = {r["trail_id"]: r for r in read_csv("trails.csv")}
    for r in rows.values():
        for col in ("season_ok_months", "closed_months", "icy_months"):
            months = [int(m) for m in r[col].split(";") if m]
            assert all(1 <= m <= 12 for m in months), (r["trail_id"], col)
        ok = {int(m) for m in r["season_ok_months"].split(";") if m}
        closed = {int(m) for m in r["closed_months"].split(";") if m}
        assert not ok & closed, r["trail_id"]
    # Dec 3 demo: Glacier Point Road and the Mist Trail are closed in December.
    for tid in (
        "yose-sentinel-dome",
        "yose-taft-point",
        "yose-dewey-point",
        "yose-mist-vernal",
    ):
        assert "12" in rows[tid]["closed_months"].split(";"), tid
    # Falcon nesting (NPS news releases): Precipice and Valley Cove closed March-July,
    # reopening announced around August. Only fall is both open and recommended.
    assert rows["acad-flying-mountain"]["closed_months"] == "3;4;5;6;7"
    assert rows["acad-flying-mountain"]["uncertain_months"] == "8"
    # Park Loop Road is closed to cars Dec 1 to Apr 15 (NPS hours page). Only the section from the
    # Entrance Station to Otter Cliff Road stays open, so trailheads north of it close in winter.
    assert (
        rows["acad-precipice"]["closed_months"] == "1;2;3;4;5;6;7;12"
    )  # winter + falcons
    assert rows["acad-precipice"]["uncertain_months"] == "8"
    assert rows["acad-precipice"]["season_ok_months"] == "9;10;11"
    for tid in ("acad-bubbles", "acad-cadillac-north-ridge"):
        assert rows[tid]["closed_months"] == "1;2;3;12", tid
        assert rows[tid]["uncertain_months"] == "4", tid
    # Trailheads on the winter-open section, Jordan Pond Road or Route 3 stay open in December.
    for tid in (
        "acad-ocean-path",
        "acad-great-head",
        "acad-beehive",
        "acad-gorham-mountain",
        "acad-jordan-pond-path",
        "acad-cadillac-south-ridge",
    ):
        assert "12" not in rows[tid]["closed_months"].split(";"), tid


@needs_trails
def test_every_trail_has_hazards_or_says_none() -> None:
    for r in read_csv("trails.csv"):
        assert r["hazards"], r["trail_id"]


@needs_trails
def test_exposure_flags() -> None:
    rows = {r["trail_id"]: r for r in read_csv("trails.csv")}
    for tid in ("yose-taft-point", "acad-beehive", "acad-precipice", "acad-ocean-path"):
        assert rows[tid]["cliff_exposure"] == "True", tid
    assert rows["yose-sentinel-dome"]["storm_exposure"] == "True"


@needs_trails
def test_overlaps_are_symmetric_and_catch_the_mist_trail() -> None:
    rows = {r["trail_id"]: r for r in read_csv("trails.csv")}
    for tid, r in rows.items():
        for other in filter(None, r["overlaps_with"].split(";")):
            assert tid in rows[other]["overlaps_with"].split(";"), (tid, other)
    assert set(rows["yose-vernal-footbridge"]["overlaps_with"].split(";")) == {
        "yose-mist-vernal",
        "yose-mist-nevada",
    }


def test_peak_season_dates_for_2027() -> None:
    rows = {r["name"]: r for r in read_csv("campgrounds.csv")}
    assert rows["Upper Pines"]["stay_limit_peak_start"] == "2027-05-01"
    assert rows["Upper Pines"]["stay_limit_peak_end"] == "2027-09-15"
    assert rows["Upper Pines"]["stay_limit_peak_scope_code"] == "valley_and_wawona"
    # Friday before Memorial Day (May 31, 2027) and Columbus Day (Oct 11, 2027).
    assert rows["Blackwoods"]["stay_limit_peak_start"] == "2027-05-28"
    assert rows["Blackwoods"]["stay_limit_peak_end"] == "2027-10-11"
    assert rows["Seawall"]["stay_limit_peak_scope_code"] == "park"
