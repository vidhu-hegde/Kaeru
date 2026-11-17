"""The Monitor: given the current availability, which openings are NEW for which watch?

First poll of a watch only learns what is already open (a baseline). After that, an opening is
reported once; if the site is taken and later free again, it is a new opening."""

from __future__ import annotations

import socket
from datetime import date, timedelta

import pytest
from monitor_helpers import (
    DEC,
    NOV,
    T0,
    UPPER_PINES,
    FakeSource,
    info,
    make_watch,
    minutes,
    nights,
    nov,
    site,
)

from monitor.errors import AvailabilityBlocked
from monitor.monitor import Monitor
from monitor.seen import JsonFileSeenStore, MemorySeenStore


def world(avail=(), campsite_id="100", **site_kwargs):
    """A source where one site has `avail` November days free, and a Monitor on it."""
    source = FakeSource()
    source.put([site(campsite_id, nights(avail), **site_kwargs)])
    infos = {campsite_id: info(campsite_id)}
    return source, Monitor(source, infos, MemorySeenStore())


def free(source, avail, campsite_id="100", at=T0, origin="real"):
    source.put([site(campsite_id, nights(avail))], taken_at=at, origin=origin)


def test_the_first_poll_reports_nothing_even_if_sites_are_already_free():
    _, monitor = world(avail=(20, 21))
    assert monitor.poll([make_watch()], T0) == []


def test_a_site_that_becomes_free_is_reported_once():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21), at=T0 + minutes(5))
    found = monitor.poll([make_watch()], T0 + minutes(5))
    assert len(found) == 1
    o = found[0]
    assert (o.watch_id, o.campground_id, o.campsite_id) == ("w1", UPPER_PINES, "100")
    assert (o.start_date, o.end_date, o.nights) == (nov(20), nov(22), 2)
    assert o.opening_id == "w1|100|2026-11-20|2026-11-22"
    assert (o.site_name, o.loop) == ("S100", "Upper Pines")
    assert o.first_seen_at == T0 + minutes(5)


def test_the_same_opening_is_never_reported_twice():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21), at=T0 + minutes(5))
    assert len(monitor.poll([make_watch()], T0 + minutes(5))) == 1
    for n in (10, 15, 20):
        assert monitor.poll([make_watch()], T0 + minutes(n)) == []


def test_a_site_taken_and_later_free_again_is_a_new_opening():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    first = monitor.poll([make_watch()], T0 + minutes(5))[0]
    free(source, ())
    assert monitor.poll([make_watch()], T0 + minutes(10)) == []
    free(source, (20, 21))
    again = monitor.poll([make_watch()], T0 + minutes(15))
    assert len(again) == 1
    assert again[0].opening_id == first.opening_id
    assert again[0].first_seen_at == T0 + minutes(15)
    assert again[0].first_seen_at != first.first_seen_at


def test_one_free_night_is_not_enough_for_two_nights_but_the_second_makes_an_opening():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20,))
    assert monitor.poll([make_watch()], T0 + minutes(5)) == []
    free(source, (20, 21))
    assert len(monitor.poll([make_watch()], T0 + minutes(10))) == 1


def test_an_opening_that_grows_is_reported_again_because_it_is_a_better_one():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    monitor.poll([make_watch()], T0 + minutes(5))
    free(source, (20, 21, 22))
    grown = monitor.poll([make_watch()], T0 + minutes(10))
    assert [(o.start_date, o.end_date) for o in grown] == [(nov(20), nov(23))]


def test_free_nights_outside_the_watch_dates_are_ignored():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (16, 17, 25, 26, 27))
    assert monitor.poll([make_watch()], T0 + minutes(5)) == []


def test_the_opening_is_cut_to_the_watch_dates():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (18, 19, 20, 21))
    got = monitor.poll([make_watch()], T0 + minutes(5))
    assert [(o.start_date, o.end_date) for o in got] == [(nov(20), nov(22))]


def test_a_watch_filter_keeps_out_sites_that_do_not_fit():
    source = FakeSource()
    source.put([site("100", nights()), site("101", nights())])
    infos = {"100": info("100", max_people=2), "101": info("101", max_people=6)}
    monitor = Monitor(source, infos, MemorySeenStore())
    watch = make_watch(filters={"min_people": 4})
    monitor.poll([watch], T0)
    source.put([site("100", nights((20, 21))), site("101", nights((20, 21)))])
    got = monitor.poll([watch], T0 + minutes(5))
    assert [o.campsite_id for o in got] == ["101"]


def test_a_site_missing_from_our_table_still_matches_when_the_watch_has_no_filters():
    source = FakeSource()
    source.put([site("999", nights(), name="X9", loop="Somewhere")])
    monitor = Monitor(source, {}, MemorySeenStore())
    monitor.poll([make_watch()], T0)
    source.put([site("999", nights((20, 21)), name="X9", loop="Somewhere")])
    got = monitor.poll([make_watch()], T0 + minutes(5))
    assert [(o.campsite_id, o.site_name, o.loop) for o in got] == [
        ("999", "X9", "Somewhere")
    ]


def test_the_table_wins_over_the_answer_for_name_loop_and_type():
    source = FakeSource()
    source.put([site("100", nights())])
    table = {"100": info("100", site_name="044", loop="Loop Z", site_type="RV")}
    monitor = Monitor(source, table, MemorySeenStore())
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    o = monitor.poll([make_watch()], T0 + minutes(5))[0]
    assert (o.site_name, o.loop, o.site_type) == ("044", "Loop Z", "RV")


def test_two_watches_on_the_same_site_each_get_their_own_opening():
    source, monitor = world()
    watches = [make_watch(watch_id="w1"), make_watch(watch_id="w2")]
    monitor.poll(watches, T0)
    free(source, (20, 21))
    got = monitor.poll(watches, T0 + minutes(5))
    assert [o.watch_id for o in got] == ["w1", "w2"]


def test_an_inactive_watch_is_not_checked():
    source, monitor = world()
    monitor.poll([make_watch(active=False)], T0)
    assert source.asked == []


def test_only_the_campgrounds_of_the_watch_are_asked_for():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    assert {cg for cg, _ in source.asked} == {UPPER_PINES}


def test_a_watch_added_later_gets_its_own_baseline():
    source, monitor = world()
    monitor.poll([make_watch(watch_id="w1")], T0)
    free(source, (20, 21))
    both = [make_watch(watch_id="w1"), make_watch(watch_id="w2")]
    got = monitor.poll(both, T0 + minutes(5))
    assert [o.watch_id for o in got] == ["w1"]  # w2 only learned what was already open


def test_existing_openings_can_be_reported_on_the_first_poll_if_asked():
    source = FakeSource()
    source.put([site("100", nights((20, 21)))])
    monitor = Monitor(
        source, {"100": info("100")}, MemorySeenStore(), report_existing=True
    )
    assert len(monitor.poll([make_watch()], T0)) == 1
    assert monitor.poll([make_watch()], T0 + minutes(5)) == []


def test_a_watch_over_two_months_joins_the_nights_across_the_month_end():
    source = FakeSource()
    source.put([site("100", nights(days=range(25, 31)))], month=NOV)
    source.put([site("100", nights(days=range(1, 6), month=12))], month=DEC)
    monitor = Monitor(source, {"100": info("100")}, MemorySeenStore())
    watch = make_watch(start_date=nov(28), end_date=date(2026, 12, 3), min_nights=3)
    monitor.poll([watch], T0)
    source.put([site("100", nights((29, 30), days=range(25, 31)))], month=NOV)
    source.put([site("100", nights((1,), days=range(1, 6), month=12))], month=DEC)
    got = monitor.poll([watch], T0 + minutes(5))
    assert [(o.start_date, o.end_date, o.nights) for o in got] == [
        (nov(29), date(2026, 12, 2), 3)
    ]


# ---- trust: where the answer came from, and what happens when the source fails -------------


def test_the_opening_says_which_answer_it_came_from_and_whether_it_is_real():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21), at=T0 + minutes(3))
    o = monitor.poll([make_watch()], T0 + minutes(5))[0]
    assert o.provenance.fetched_at == T0 + minutes(3)
    assert "fake source" in o.provenance.source
    assert "[real]" in o.provenance.source


def test_a_synthetic_answer_is_labelled_synthetic():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21), origin="synthetic")
    o = monitor.poll([make_watch()], T0 + minutes(5))[0]
    assert "[synthetic]" in o.provenance.source


def test_a_source_that_is_down_gives_no_openings_and_a_warning():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    source.down.add((UPPER_PINES, NOV))
    assert monitor.poll([make_watch()], T0 + minutes(5)) == []
    assert "232447" in monitor.warnings[0]
    assert "out of date" in monitor.warnings[0]


def test_a_failed_poll_does_not_make_open_sites_look_new_afterwards():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    assert len(monitor.poll([make_watch()], T0 + minutes(5))) == 1
    source.down.add((UPPER_PINES, NOV))
    monitor.poll([make_watch()], T0 + minutes(10))
    source.down.clear()
    assert monitor.poll([make_watch()], T0 + minutes(15)) == []


def test_a_failed_poll_does_not_lose_a_site_that_was_taken_meanwhile():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    monitor.poll([make_watch()], T0 + minutes(5))
    source.down.add((UPPER_PINES, NOV))
    monitor.poll([make_watch()], T0 + minutes(10))
    source.down.clear()
    free(source, ())  # taken while we could not see
    assert monitor.poll([make_watch()], T0 + minutes(15)) == []
    free(source, (20, 21))  # and free again: a new opening
    assert len(monitor.poll([make_watch()], T0 + minutes(20))) == 1


def test_if_one_month_of_a_watch_fails_the_whole_campground_is_skipped():
    source = FakeSource()
    source.put([site("100", nights(days=range(25, 31)))], month=NOV)
    source.put([site("100", nights(days=range(1, 6), month=12))], month=DEC)
    monitor = Monitor(source, {"100": info("100")}, MemorySeenStore())
    watch = make_watch(start_date=nov(28), end_date=date(2026, 12, 3), min_nights=2)
    monitor.poll([watch], T0)
    source.put([site("100", nights((29, 30), days=range(25, 31)))], month=NOV)
    source.down.add((UPPER_PINES, DEC))
    assert monitor.poll([watch], T0 + minutes(5)) == []
    assert monitor.warnings


def test_the_warnings_start_fresh_on_each_poll():
    source, monitor = world()
    source.down.add((UPPER_PINES, NOV))
    monitor.poll([make_watch()], T0)
    assert monitor.warnings
    source.down.clear()
    monitor.poll([make_watch()], T0 + minutes(5))
    assert monitor.warnings == []


def test_a_block_stops_the_poll_and_changes_nothing():
    source, monitor = world()
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    source.blocked = True
    with pytest.raises(AvailabilityBlocked):
        monitor.poll([make_watch()], T0 + minutes(5))
    source.blocked = False
    assert len(monitor.poll([make_watch()], T0 + minutes(10))) == 1  # not lost


# ---- restart safety ----------------------------------------------------------------------


def test_a_restart_does_not_alert_again_for_an_opening_already_reported(tmp_path):
    path = tmp_path / "seen.json"
    source = FakeSource()
    source.put([site("100", nights())])
    first = Monitor(source, {"100": info("100")}, JsonFileSeenStore(path))
    first.poll([make_watch()], T0)
    free(source, (20, 21))
    assert len(first.poll([make_watch()], T0 + minutes(5))) == 1

    restarted = Monitor(source, {"100": info("100")}, JsonFileSeenStore(path))
    assert restarted.poll([make_watch()], T0 + minutes(10)) == []


def test_a_restart_remembers_the_baseline_so_new_openings_are_not_missed(tmp_path):
    path = tmp_path / "seen.json"
    source = FakeSource()
    source.put([site("100", nights())])
    Monitor(source, {"100": info("100")}, JsonFileSeenStore(path)).poll(
        [make_watch()], T0
    )
    free(source, (20, 21))
    restarted = Monitor(source, {"100": info("100")}, JsonFileSeenStore(path))
    assert len(restarted.poll([make_watch()], T0 + minutes(5))) == 1


def test_the_state_is_saved_before_the_openings_are_handed_over(tmp_path):
    """If we crash after handing over, a restart must not hand the same opening over again."""
    path = tmp_path / "seen.json"
    source = FakeSource()
    source.put([site("100", nights())])
    monitor = Monitor(source, {"100": info("100")}, JsonFileSeenStore(path))
    monitor.poll([make_watch()], T0)
    free(source, (20, 21))
    monitor.poll([make_watch()], T0 + minutes(5))
    saved = JsonFileSeenStore(path).load()
    assert "w1|100|2026-11-20|2026-11-22" in saved.open


# ---- boundaries --------------------------------------------------------------------------


def test_polling_makes_no_network_connection(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("the Monitor must not open connections itself")

    monkeypatch.setattr(socket, "socket", refuse)
    _source, monitor = world()
    monitor.poll([make_watch()], T0)


def test_the_poll_time_must_have_a_timezone():
    _, monitor = world()
    with pytest.raises(ValueError, match="timezone"):
        monitor.poll([make_watch()], T0.replace(tzinfo=None))


def test_openings_come_out_in_a_fixed_order():
    source = FakeSource()
    source.put([site("200", nights()), site("100", nights())])
    infos = {"100": info("100"), "200": info("200")}
    monitor = Monitor(source, infos, MemorySeenStore())
    monitor.poll([make_watch()], T0)
    source.put([site("200", nights((20, 21))), site("100", nights((20, 21)))])
    got = monitor.poll([make_watch()], T0 + timedelta(minutes=5))
    assert [o.campsite_id for o in got] == ["100", "200"]
