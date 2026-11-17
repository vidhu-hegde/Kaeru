"""A synthetic cancellation: copy a real snapshot and free some nights of one site. It is always
labelled synthetic, and it refuses to invent anything that is not already in the snapshot."""

from __future__ import annotations

import pytest
from monitor_helpers import NOV, T0, make_snapshot_of, minutes, nights, nov, site

from monitor.inject import InjectionError, inject_cancellation


def base():
    return make_snapshot_of([site("100", nights()), site("101", nights((20,)))])


def test_the_chosen_nights_become_available_and_nothing_else_changes():
    snap = base()
    got = inject_cancellation(snap, "100", nov(20), nov(23), T0 + minutes(5))
    changed = got.month.sites[0].nights
    assert [n for n, s in changed.items() if s == "available"] == [
        nov(20),
        nov(21),
        nov(22),
    ]
    assert changed[nov(23)] == "reserved"
    assert got.month.sites[1] == snap.month.sites[1]


def test_the_result_is_labelled_synthetic_and_says_so_in_the_source():
    got = inject_cancellation(base(), "100", nov(20), nov(22), T0 + minutes(5))
    assert got.origin == "synthetic"
    assert "synthetic" in got.source
    assert got.taken_at == T0 + minutes(5)
    assert got.month.campground_id == 232447
    assert got.month.month == NOV


def test_the_original_snapshot_is_not_changed():
    snap = base()
    inject_cancellation(snap, "100", nov(20), nov(22), T0 + minutes(5))
    assert snap == base()
    assert snap.origin == "real"


def test_an_unknown_campsite_is_refused():
    with pytest.raises(InjectionError, match="999"):
        inject_cancellation(base(), "999", nov(20), nov(22), T0 + minutes(5))


def test_a_night_that_is_not_in_the_snapshot_is_refused():
    with pytest.raises(InjectionError, match="2026-11-10"):
        inject_cancellation(base(), "100", nov(10), nov(12), T0 + minutes(5))


def test_a_night_that_is_already_free_is_not_a_cancellation():
    with pytest.raises(InjectionError, match="already"):
        inject_cancellation(base(), "101", nov(20), nov(22), T0 + minutes(5))


def test_it_cannot_go_back_in_time():
    with pytest.raises(InjectionError, match="after"):
        inject_cancellation(base(), "100", nov(20), nov(22), T0)


def test_the_end_must_be_after_the_start():
    with pytest.raises(InjectionError, match="end"):
        inject_cancellation(base(), "100", nov(22), nov(22), T0 + minutes(5))
