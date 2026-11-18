"""A slow Check-in tick (alerting contacts, maybe with an AI call) must not freeze the app."""

from __future__ import annotations

import threading
import time

from orch_helpers import REF, start_on_time, to_plan_ready

from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.stubs import StubCheckIn

S = TripStatus


class SlowCheckIn(StubCheckIn):
    """`tick` reports REF as overdue, but only after the test lets it go."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def tick(self, now):
        self.entered.set()
        assert self.release.wait(5), "the test never released the tick"
        old = self.started[REF]
        return [old.model_copy(update={"status": "overdue"})]


def _running_hike():
    checkin = SlowCheckIn()
    orch = Orchestrator(make_stub_agents(checkin=checkin), clock=lambda: fakes.NOW)
    to_plan_ready(orch)
    start_on_time(orch)
    results: list = []
    ticker = threading.Thread(target=lambda: results.append(orch.tick_checkins()))
    ticker.start()
    assert checkin.entered.wait(5)
    return orch, checkin, ticker, results


def test_a_slow_tick_does_not_block_other_requests():
    orch, checkin, ticker, _ = _running_hike()
    started = time.monotonic()
    other = orch.create_trip(user_id="u-other")  # needs the Orchestrator's lock
    assert orch.get("t-1").status == S.HIKE_ACTIVE
    assert orch.list_trips("u-other") == [other]
    assert time.monotonic() - started < 1.0  # answered while the tick was still running
    assert ticker.is_alive()
    checkin.release.set()
    ticker.join(5)


def test_the_tick_still_marks_the_trip_overdue_when_it_finishes():
    orch, checkin, ticker, results = _running_hike()
    checkin.release.set()
    ticker.join(5)
    assert [r.applied for r in results[0]] == [True]
    assert orch.get("t-1").status == S.OVERDUE


def test_im_back_during_a_slow_tick_waits_its_turn_and_wins():
    """The hiker taps 'I'm back' while the tick is still alerting. The tap is never lost, and the
    late 'overdue' news does not push a finished trip back to overdue."""
    orch, checkin, ticker, results = _running_hike()
    tapped: list = []
    tap = threading.Thread(target=lambda: tapped.append(orch.check_in("t-1", REF)))
    tap.start()
    time.sleep(0.2)
    assert tap.is_alive()  # waiting for the Check-in agent, which the tick is using
    checkin.release.set()
    ticker.join(5)
    tap.join(5)
    assert tapped and orch.get("t-1").status == S.COMPLETED
    assert [r.applied for r in results[0]] == [False]  # overdue news arrived too late
