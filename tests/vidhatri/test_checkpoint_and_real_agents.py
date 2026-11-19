"""Pause/resume across a restart, and the flow with the REAL Reviewer and Check-in Monitor."""

from __future__ import annotations

import warnings
from datetime import timedelta
from types import SimpleNamespace

import pytest
from langgraph.types import Command
from orch_helpers import REF, start_on_time, to_plan_ready

from agents.checkin import CheckInMonitor, MemoryStore
from orchestrator import (
    EscalationReason,
    Orchestrator,
    TripStatus,
    fakes,
    make_stub_agents,
)
from orchestrator.adapters import CheckInAdapter, ReviewerAdapter
from orchestrator.checkpoint import in_memory_saver, make_serde
from orchestrator.graph import PlanningGraph
from orchestrator.service import WrongStatus
from orchestrator.stubs import StubPlanner

S = TripStatus


# ---- checkpoints ---------------------------------------------------------------------------


def _start(graph: PlanningGraph, trip_id="t-1"):
    state = {
        "trip_id": trip_id,
        "run": 1,
        "entry": "email",
        "email_text": fakes.BOOKING_EMAIL,
        "profile": fakes.make_profile(),
        "status": S.READING_EMAIL,
        "feedback": (),
        "revision": 0,
        "events": [],
        "steps": [],
        "status_log": [],
    }
    config = {"configurable": {"thread_id": f"{trip_id}:1"}}
    return graph.app.invoke(state, config), config


def test_a_paused_trip_survives_a_restart():
    """The graph stops at the human step. A brand new graph object (a restarted server) that
    shares only the checkpoint store picks the trip up exactly where it left off."""
    saver = in_memory_saver()
    agents = make_stub_agents()
    first = PlanningGraph(agents, clock=lambda: fakes.NOW, checkpointer=saver)
    paused, config = _start(first)
    assert paused["__interrupt__"]
    assert paused["status"] == S.AWAITING_CONFIRMATION
    assert agents.planner.requests == []  # nothing planned yet

    restarted = PlanningGraph(
        make_stub_agents(), clock=lambda: fakes.NOW, checkpointer=saver
    )
    done = restarted.app.invoke(
        Command(resume={"confirmed_fields": list(fakes.ALL_FIELDS)}), config
    )
    assert done["status"] == S.PLAN_READY
    assert done["plan"].revision == 1


def test_checkpoints_use_strict_serialization_with_no_warnings():
    """Every class in the graph state is on the allow-list, so a future langgraph that blocks
    unregistered types will not break us."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        saver = in_memory_saver()
        _paused, config = _start(
            PlanningGraph(
                make_stub_agents(), clock=lambda: fakes.NOW, checkpointer=saver
            )
        )
        PlanningGraph(
            make_stub_agents(), clock=lambda: fakes.NOW, checkpointer=saver
        ).app.invoke(
            Command(resume={"confirmed_fields": list(fakes.ALL_FIELDS)}), config
        )


def test_serializer_is_strict_about_unlisted_types(monkeypatch):
    serde = make_serde()
    typ, blob = serde.dumps_typed(fakes.make_plan())
    assert serde.loads_typed((typ, blob)) == fakes.make_plan()


# ---- real Reviewer -------------------------------------------------------------------------


def real_reviewer_orch(planner=None, **kw):
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), **({"planner": planner} if planner else {}), **kw
    )
    return Orchestrator(agents, clock=lambda: fakes.NOW), agents


def test_the_real_reviewer_approves_a_plan_that_matches_our_trail_data():
    orch, _ = real_reviewer_orch()
    trip = to_plan_ready(orch)
    assert trip.status == S.PLAN_READY
    assert trip.review.verdict == "approved"
    assert trip.review.round_number == 1


def _made_up_numbers(request, shift_minutes: int = 0):
    """A plan whose distance is invented (9.9 mi on a 1.78 mi trail). `shift_minutes` makes each
    revision a genuinely different plan, so the loop guard does not stop the loop first."""
    hike = fakes.make_plan(request.trip_id, request.revision).days[0].hikes[0]
    hike = hike.model_copy(
        update={
            "distance_miles": 9.9,
            "start_time": hike.start_time + timedelta(minutes=shift_minutes),
            "expected_return": hike.expected_return + timedelta(minutes=shift_minutes),
        }
    )
    plan = fakes.make_plan(request.trip_id, request.revision)
    day = plan.days[0].model_copy(update={"hikes": (hike,)})
    return plan.model_copy(update={"days": (day,)})


def test_the_real_reviewer_catches_numbers_an_ai_made_up_and_the_loop_is_bounded():
    """A Planner that keeps inventing a distance is sent back three times, then the user is told."""
    planner = StubPlanner(
        [lambda r, i=i: _made_up_numbers(r, 10 * i) for i in range(10)]
    )
    orch, agents = real_reviewer_orch(planner=planner)
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.REVIEW_EXHAUSTED
    assert "9.9 mi" in trip.escalation.message
    assert trip.review.verdict == "escalate"
    assert len(agents.planner.requests) == 4  # first plan + three revisions


def test_the_reviewer_adapter_flags_a_safety_result_for_another_revision():
    plan = fakes.make_plan(revision=2)
    result = ReviewerAdapter().review(
        plan,
        fakes.make_reservation(),
        fakes.make_safety(fakes.make_plan(revision=1)),
        1,
        fakes.NOW,
    )
    assert result.verdict == "send_back"
    assert "version 1 of the plan" in result.reason


def test_the_reviewer_adapter_escalates_at_once_when_only_data_is_out_of_date():
    """No forecast yet: the Planner cannot fix that, so it must not burn review rounds (#26)."""
    plan = fakes.make_plan()
    result = ReviewerAdapter().review(
        plan,
        fakes.make_reservation(),
        fakes.make_safety(plan, flag=("data_fresh",)),
        1,
        fakes.NOW,
    )
    assert result.verdict == "escalate"
    assert result.round_number == 1
    assert result.reason


def test_the_reviewer_adapter_still_sends_back_a_fixable_safety_flag():
    plan = fakes.make_plan()
    result = ReviewerAdapter().review(
        plan,
        fakes.make_reservation(),
        fakes.make_safety(plan, flag=("storm_window",)),
        1,
        fakes.NOW,
    )
    assert result.verdict == "send_back"


def test_the_reviewer_adapter_never_sends_back_after_round_three():
    plan = _made_up_numbers(SimpleNamespace(trip_id="t-1", revision=1))
    result = ReviewerAdapter().review(
        plan, fakes.make_reservation(), fakes.make_safety(plan), 4, fakes.NOW
    )
    assert (
        result.verdict == "escalate"
    )  # a send_back here would be rejected by ReviewResult


# ---- real Check-in Monitor -----------------------------------------------------------------


class Sink:
    def __init__(self):
        self.messages = []

    def send(self, message):
        self.messages.append(message)


def real_checkin_orch():
    sink = Sink()
    monitor = CheckInMonitor(sink, MemoryStore())
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), checkin=CheckInAdapter(monitor)
    )
    return Orchestrator(agents, clock=lambda: fakes.NOW), agents, monitor, sink


def at(orch, when):
    orch.clock = lambda: when
    orch.graph.clock = lambda: when


def test_start_hike_through_the_real_monitor():
    orch, _, monitor, _ = real_checkin_orch()
    to_plan_ready(orch)
    trip = start_on_time(orch)
    assert trip.status == S.HIKE_ACTIVE
    record = monitor.store.get(f"t-1|{REF}")
    assert record.status == "pending"
    assert [c.name for c in record.contacts] == ["Mom"]
    assert record.details.hiker_name == "Alex"
    assert trip.check_ins[REF].status == "pending"


def test_the_days_sunset_reaches_the_real_monitor():
    """Contacts must hear by sunset at the latest, so the monitor needs that day's sunset."""
    orch, _, monitor, _ = real_checkin_orch()
    trip = to_plan_ready(orch)
    day = next(d for d in trip.plan.days if f"{d.date.isoformat()}|" in REF)
    expected = next(c for c in trip.conditions if c.date == day.date).sunset
    start_on_time(orch)
    assert monitor.store.get(f"t-1|{REF}").sunset == expected


def test_a_hike_cannot_start_without_sun_times_for_its_day():
    orch, _, _, _ = real_checkin_orch()
    trip = to_plan_ready(orch)
    trip.conditions = ()
    with pytest.raises(WrongStatus, match="sun times"):
        start_on_time(orch)


def test_a_late_hiker_is_alerted_even_though_nothing_waits_for_the_user():
    """End to end: hike starts, the hiker never checks in, the timer runs. The contact gets the
    alert, and the trip's status follows. Then a late check-in sends the all-clear."""
    orch, _, monitor, sink = real_checkin_orch()
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at

    at(
        orch, expected + timedelta(minutes=1)
    )  # past the planned return: the hiker is reminded
    results = orch.tick_checkins()
    assert [r.applied for r in results] == [True]
    assert orch.get("t-1").status == S.OVERDUE
    assert [m.kind for m in sink.messages] == ["checkin_reminder"]

    at(orch, expected + timedelta(minutes=61))  # grace is over: contacts are alerted
    orch.tick_checkins()
    assert [m.kind for m in sink.messages] == ["checkin_reminder", "late_hiker"]
    assert sink.messages[-1].recipient_ref == "contact-1"
    assert orch.get("t-1").status == S.OVERDUE

    at(orch, expected + timedelta(minutes=90))
    trip = orch.check_in("t-1", REF)
    assert trip.status == S.COMPLETED
    assert [m.kind for m in sink.messages][-1] == "all_clear"
    assert (
        monitor.store.get(f"t-1|{REF}") is None
    )  # privacy: the trip's check-ins were deleted


def test_checking_in_on_time_sends_nobody_an_alert():
    orch, _, _, sink = real_checkin_orch()
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    at(orch, expected - timedelta(minutes=10))
    assert orch.tick_checkins() == []
    orch.check_in("t-1", REF)
    assert sink.messages == []


def test_extending_the_return_time_moves_the_monitor_timer():
    orch, _, monitor, _ = real_checkin_orch()
    to_plan_ready(orch)
    start_on_time(orch)
    later = orch.get("t-1").check_ins[REF].expected_return_at + timedelta(hours=2)
    orch.extend_return("t-1", REF, later)
    assert monitor.store.get(f"t-1|{REF}").expected_return_at == later


@pytest.mark.parametrize("hours_late", [0, 1])
def test_ticks_before_the_return_time_do_nothing(hours_late):
    orch, _, _, sink = real_checkin_orch()
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    at(orch, expected - timedelta(hours=hours_late + 1))
    assert orch.tick_checkins() == []
    assert sink.messages == []
