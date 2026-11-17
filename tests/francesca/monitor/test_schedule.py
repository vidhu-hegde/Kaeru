"""The schedule: poll every N minutes on a clock we control, never pile up, stop when blocked."""

from __future__ import annotations

from datetime import timedelta

import pytest
from monitor_helpers import T0, UPPER_PINES, make_watch, minutes

from monitor.clock import FakeClock
from monitor.errors import AvailabilityBlocked, NetworkError
from monitor.schedule import run_schedule


def quiet_poll(log):
    def poll(now):
        log.append(now)
        return []

    return poll


def test_it_polls_at_the_start_and_then_every_interval():
    clock, log = FakeClock(T0), []
    report = run_schedule(quiet_poll(log), clock, 300, until=T0 + minutes(15))
    assert log == [T0, T0 + minutes(5), T0 + minutes(10)]
    assert report.polls == log


def test_the_end_time_is_not_polled():
    clock, log = FakeClock(T0), []
    run_schedule(quiet_poll(log), clock, 300, until=T0 + minutes(10))
    assert log == [T0, T0 + minutes(5)]


def test_an_end_time_that_has_passed_means_no_polls():
    clock, log = FakeClock(T0), []
    run_schedule(quiet_poll(log), clock, 300, until=T0)
    assert log == []


def test_openings_are_recorded_with_the_time_of_the_poll_that_found_them():
    from monitor_helpers import FakeSource, info, nights, site

    from monitor.monitor import Monitor
    from monitor.seen import MemorySeenStore

    source = FakeSource()
    source.put([site("100", nights())])
    monitor = Monitor(source, {"100": info("100")}, MemorySeenStore())
    clock = FakeClock(T0)

    def poll(now):
        if now == T0 + minutes(10):
            source.put([site("100", nights((20, 21)))], taken_at=now)
        return monitor.poll([make_watch()], now)

    report = run_schedule(poll, clock, 300, until=T0 + minutes(20))
    assert [(when, o.campsite_id) for when, o in report.found] == [
        (T0 + minutes(10), "100")
    ]


def test_a_slow_poll_makes_it_skip_ticks_instead_of_piling_up():
    clock, log = FakeClock(T0), []

    def slow(now):
        log.append(now)
        clock.sleep(7 * 60)  # takes longer than the 5 minute interval
        return []

    run_schedule(slow, clock, 300, until=T0 + minutes(30))
    assert log == [T0, T0 + minutes(10), T0 + minutes(20)]


def test_an_interval_of_zero_or_less_is_refused():
    for bad in (0, -5):
        with pytest.raises(ValueError, match="interval"):
            run_schedule(lambda now: [], FakeClock(T0), bad, until=T0 + minutes(5))


def test_a_source_error_is_recorded_and_the_schedule_goes_on():
    clock, log = FakeClock(T0), []

    def flaky(now):
        log.append(now)
        if len(log) == 2:
            raise NetworkError("connection reset")
        return []

    report = run_schedule(flaky, clock, 300, until=T0 + minutes(20))
    assert len(log) == 4
    assert len(report.errors) == 1
    assert "connection reset" in report.errors[0]


def test_a_block_stops_the_schedule_and_is_reported():
    clock, log = FakeClock(T0), []

    def blocked(now):
        log.append(now)
        if len(log) == 2:
            raise AvailabilityBlocked("blocked", retry_after_seconds=900)
        return []

    report = run_schedule(blocked, clock, 300, until=T0 + minutes(60))
    assert len(log) == 2
    assert isinstance(report.blocked, AvailabilityBlocked)
    assert report.blocked.retry_after_seconds == 900


def test_a_bug_is_not_hidden():
    def broken(now):
        raise KeyError("bug")

    with pytest.raises(KeyError):
        run_schedule(broken, FakeClock(T0), 300, until=T0 + timedelta(hours=1))


def test_the_poll_times_have_a_timezone_and_come_from_the_clock():
    clock, log = FakeClock(T0), []
    run_schedule(quiet_poll(log), clock, 60, until=T0 + minutes(3))
    assert all(t.tzinfo is not None for t in log)
    assert UPPER_PINES  # the helper module is in use
