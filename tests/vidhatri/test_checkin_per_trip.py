"""Two people on the same trail on the same day each get their own timer. A hike_ref is only
"date|trail", so before this the second person's Start failed with "this hike has already
started" and the first person's "I'm back" answered for both."""

from __future__ import annotations

from datetime import timedelta

from orch_helpers import REF, start_on_time, to_plan_ready
from test_checkpoint_and_real_agents import at

from agents.checkin import CheckInMonitor, MemoryStore
from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.adapters import CheckInAdapter, ReviewerAdapter

S = TripStatus


class Sink:
    def __init__(self) -> None:
        self.messages: list = []

    def send(self, message) -> None:
        self.messages.append(message)


def _two_trips():
    sink = Sink()
    monitor = CheckInMonitor(sink, MemoryStore())
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), checkin=CheckInAdapter(monitor)
    )
    orch = Orchestrator(agents, clock=lambda: fakes.NOW)
    for trip in ("t-1", "t-2"):
        to_plan_ready(orch, trip)
    return orch, monitor, sink


def test_the_second_person_can_start_the_same_hike():
    orch, monitor, _ = _two_trips()
    start_on_time(orch, "t-1")
    assert start_on_time(orch, "t-2").status == S.HIKE_ACTIVE
    assert len(list(monitor.store.active())) == 2
    # The page and the API still see the plain hike_ref, not the Monitor's key.
    assert list(orch.get("t-2").check_ins) == [REF]
    assert orch.get("t-2").check_ins[REF].hike_ref == REF


def test_one_persons_im_back_does_not_answer_for_the_other():
    orch, monitor, _ = _two_trips()
    start_on_time(orch, "t-1")
    start_on_time(orch, "t-2")
    assert orch.check_in("t-1", REF).status == S.COMPLETED
    assert orch.get("t-2").status == S.HIKE_ACTIVE
    assert monitor.store.get(f"t-2|{REF}").status == "pending"


def test_extending_one_return_time_moves_only_that_timer():
    orch, monitor, _ = _two_trips()
    start_on_time(orch, "t-1")
    start_on_time(orch, "t-2")
    before = monitor.store.get(f"t-2|{REF}").expected_return_at
    later = orch.get("t-1").check_ins[REF].expected_return_at + timedelta(hours=1)
    orch.extend_return("t-1", REF, later)
    assert monitor.store.get(f"t-1|{REF}").expected_return_at == later
    assert monitor.store.get(f"t-2|{REF}").expected_return_at == before


def test_a_late_hike_alerts_only_the_late_persons_contacts():
    orch, _, sink = _two_trips()
    start_on_time(orch, "t-1")
    start_on_time(orch, "t-2")
    orch.check_in("t-1", REF)  # t-1 is back, t-2 is not
    expected = orch.get("t-2").check_ins[REF].expected_return_at
    at(orch, expected + timedelta(hours=3))
    orch.tick_checkins()
    assert orch.get("t-2").check_ins[REF].status == "escalated"
    late = [m for m in sink.messages if m.kind == "late_hiker"]
    assert late and all(m.related_id.startswith("t-2|") for m in late)
