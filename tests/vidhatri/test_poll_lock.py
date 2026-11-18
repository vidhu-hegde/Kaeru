"""A slow availability poll must not freeze the app, and the console alert must not log the text."""

from __future__ import annotations

import logging
import threading
import time

from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.service import AvailabilityBlocked
from orchestrator.stubs import StubMonitor

S = TripStatus


class SlowMonitor(StubMonitor):
    """`poll` waits until the test lets it go (the real Monitor waits between requests)."""

    def __init__(self, openings=()) -> None:
        super().__init__(openings)
        self.entered = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def poll(self, watches, now):
        self.calls += 1
        self.entered.set()
        assert self.release.wait(5), "the test never released the poll"
        return super().poll(watches, now)


def _watching(monitor):
    orch = Orchestrator(make_stub_agents(monitor=monitor), clock=lambda: fakes.NOW)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    assert orch.get("t-1").status == S.WATCHING
    results: list = []
    poller = threading.Thread(target=lambda: results.append(orch.poll_availability()))
    poller.start()
    assert monitor.entered.wait(5)
    return orch, poller, results


def test_a_slow_poll_does_not_block_other_requests():
    monitor = SlowMonitor([fakes.make_opening()])
    orch, poller, _ = _watching(monitor)
    started = time.monotonic()
    other = orch.create_trip(user_id="u-other")  # needs the Orchestrator's lock
    assert orch.list_trips("u-other") == [other]
    assert orch.get("t-1").status == S.WATCHING
    assert time.monotonic() - started < 1.0  # answered while the poll was still running
    assert poller.is_alive()
    monitor.release.set()
    poller.join(5)


def test_the_poll_still_turns_the_opening_into_an_alert_when_it_finishes():
    monitor = SlowMonitor([fakes.make_opening()])
    orch, poller, results = _watching(monitor)
    monitor.release.set()
    poller.join(5)
    assert [r.applied for r in results[0]] == [True]
    assert orch.get("t-1").status == S.AWAITING_BOOKING


def test_a_trip_cancelled_during_the_poll_gets_no_alert():
    monitor = SlowMonitor([fakes.make_opening()])
    orch, poller, results = _watching(monitor)
    orch.cancel("t-1")  # the user cancels while the Monitor is still working
    monitor.release.set()
    poller.join(5)
    assert results[0] == []
    assert orch.get("t-1").status == S.CANCELLED


def test_two_polls_never_run_the_monitor_at_the_same_time():
    monitor = SlowMonitor()
    orch, first, _ = _watching(monitor)
    second = threading.Thread(target=orch.poll_availability)
    second.start()
    time.sleep(0.3)
    assert monitor.calls == 1  # the second poll waits its turn
    monitor.release.set()
    first.join(5)
    second.join(5)
    assert monitor.calls == 2


def test_a_blocked_poll_still_pauses_the_watch():
    class Blocked(SlowMonitor):
        def poll(self, watches, now):
            self.entered.set()
            raise AvailabilityBlocked("429")

    monitor = Blocked()
    orch = Orchestrator(make_stub_agents(monitor=monitor), clock=lambda: fakes.NOW)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    assert orch.poll_availability() == []
    assert orch.get("t-1").status == S.ESCALATED


def test_the_console_notifier_logs_the_kind_but_never_the_text(caplog):
    from agents.checkin.monitor import Message
    from app.wiring import ConsoleNotifier

    message = Message(
        kind="late_hiker",
        recipient_ref="c-1",
        body="Maya Rivera has not checked in from Jordan Pond Path (due 3:00 pm).",
        related_id="2027-07-15|acad-jordan-pond-path",
        idempotency_key="k",
        created_at=fakes.NOW,
    )
    notifier = ConsoleNotifier()
    with caplog.at_level(logging.WARNING):
        notifier.send(message)
    logged = caplog.text
    assert "late_hiker" in logged and "2027-07-15|acad-jordan-pond-path" in logged
    assert "NOT SENT" in logged
    for private in ("Maya", "Rivera", "Jordan Pond Path (due", "3:00 pm"):
        assert private not in logged
    assert notifier.messages == [message]  # the full text is still kept for tests
