"""The pure rules: runs of nights, the dedupe key, and the watch filters. No clock, no files."""

from __future__ import annotations

from datetime import date

import pytest
from monitor_helpers import info, nov

from monitor.core import candidate_runs, dedupe_key, runs, site_ok
from schemas.watch import WatchFilters

# ---- runs of nights ----------------------------------------------------------------------


def test_consecutive_nights_make_one_run_that_ends_on_the_departure_day():
    assert runs([nov(20), nov(21), nov(22)]) == [(nov(20), nov(23))]


def test_a_gap_splits_runs():
    assert runs([nov(20), nov(21), nov(23)]) == [(nov(20), nov(22)), (nov(23), nov(24))]


def test_order_and_duplicates_do_not_matter():
    assert runs([nov(22), nov(20), nov(21), nov(21)]) == [(nov(20), nov(23))]


def test_no_nights_no_runs():
    assert runs([]) == []


def test_runs_cross_a_month_end():
    assert runs([date(2026, 11, 30), date(2026, 12, 1)]) == [
        (date(2026, 11, 30), date(2026, 12, 2))
    ]


# ---- the dedupe key ----------------------------------------------------------------------


def test_the_key_names_the_watch_site_and_dates():
    assert dedupe_key("w1", "100", nov(20), nov(22)) == "w1|100|2026-11-20|2026-11-22"


def test_a_different_watch_site_or_dates_is_a_different_key():
    base = dedupe_key("w1", "100", nov(20), nov(22))
    assert dedupe_key("w2", "100", nov(20), nov(22)) != base
    assert dedupe_key("w1", "101", nov(20), nov(22)) != base
    assert dedupe_key("w1", "100", nov(20), nov(23)) != base


# ---- which runs count for a watch --------------------------------------------------------


def test_a_run_shorter_than_min_nights_is_not_an_opening():
    got = candidate_runs({"100": {nov(20)}}, nov(20), nov(25), min_nights=2)
    assert got == []


def test_a_run_of_min_nights_is_an_opening():
    got = candidate_runs({"100": {nov(20), nov(21)}}, nov(20), nov(25), min_nights=2)
    assert got == [("100", nov(20), nov(22))]


def test_a_run_is_cut_to_the_watch_dates():
    free = {nov(18), nov(19), nov(20), nov(21), nov(24), nov(25), nov(26)}
    got = candidate_runs({"100": free}, nov(20), nov(25), min_nights=2)
    # nights 18, 19 are before the watch; 25, 26 are on or after the departure day
    assert got == [("100", nov(20), nov(22))]


def test_a_cut_that_is_too_short_is_dropped():
    got = candidate_runs({"100": {nov(19), nov(20)}}, nov(20), nov(25), min_nights=2)
    assert got == []


def test_several_sites_and_runs_come_out_in_a_fixed_order():
    free = {
        "200": {nov(20), nov(21)},
        "100": {nov(23), nov(24), nov(20), nov(21)},
    }
    assert candidate_runs(free, nov(20), nov(25), min_nights=2) == [
        ("100", nov(20), nov(22)),
        ("100", nov(23), nov(25)),
        ("200", nov(20), nov(22)),
    ]


# ---- filters -----------------------------------------------------------------------------


def f(**kw) -> WatchFilters:
    return WatchFilters(**kw)


def test_no_filters_match_any_site_even_one_we_know_nothing_about():
    unknown = info("1", max_people=None, max_vehicle_length_ft=None, equipment=())
    assert site_ok(f(), unknown)


@pytest.mark.parametrize(
    ("flt", "site_kwargs", "expected"),
    [
        (f(site_types=("STANDARD NONELECTRIC",)), {}, True),
        (f(site_types=("RV NONELECTRIC",)), {}, False),
        (f(site_types=("RV NONELECTRIC", "STANDARD NONELECTRIC")), {}, True),
        (f(loops=("Upper Pines",)), {}, True),
        (f(loops=("Lower Pines",)), {}, False),
        (f(min_people=6), {"max_people": 6}, True),
        (f(min_people=7), {"max_people": 6}, False),
        (f(accessible=True), {"accessible": True}, True),
        (f(accessible=True), {"accessible": False}, False),
        (f(accessible=False), {"accessible": False}, True),
        (f(accessible=False), {"accessible": True}, False),
        (f(equipment=("Trailer",)), {}, True),
        (f(equipment=("RV", "Trailer")), {}, True),  # ANY of them
        (f(equipment=("RV",)), {}, False),
        (f(vehicle_length_ft=27), {"max_vehicle_length_ft": 27}, True),
        (f(vehicle_length_ft=28), {"max_vehicle_length_ft": 27}, False),
    ],
)
def test_each_filter(flt, site_kwargs, expected):
    assert site_ok(flt, info("1", **site_kwargs)) is expected


def test_all_filters_must_hold_together():
    flt = f(loops=("Upper Pines",), min_people=4, equipment=("Trailer",))
    assert site_ok(flt, info("1"))
    assert not site_ok(flt, info("1", max_people=2))


@pytest.mark.parametrize(
    "flt",
    [
        f(min_people=2),
        f(vehicle_length_ft=20),
        f(equipment=("Trailer",)),
    ],
)
def test_a_filter_on_something_we_do_not_know_never_matches(flt):
    """We would rather miss a site than tell someone it fits when we cannot tell."""
    nothing = info("1", max_people=None, max_vehicle_length_ft=None, equipment=())
    assert not site_ok(flt, nothing)
