"""The event-driven half: openings, duplicates, stale events, hikes, overdue, privacy."""

from __future__ import annotations

import itertools
import random
from datetime import timedelta

import pytest
from orch_helpers import REF, start_on_time, to_awaiting_confirmation, to_plan_ready
from pydantic import ValidationError

from orchestrator import (
    AvailabilityBlocked,
    EscalationReason,
    InvalidTransition,
    Orchestrator,
    TripStatus,
    WrongStatus,
    fakes,
    make_stub_agents,
)
from orchestrator.events import make_event, opening_found_event
from orchestrator.status import can_transition
from orchestrator.stubs import StubMonitor, StubNotifier, StubReviewer
from schemas import CheckIn

S = TripStatus


def start_on_time_clock(orch):
    """Move the clock to the planned start of the hike (a hike only starts on its own day)."""
    when = orch.get("t-1").plan.days[0].hikes[0].start_time
    orch.clock = lambda: when


def watching(make, **overrides):
    orch, agents = make(**overrides)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    return orch, agents


def opening_event(seq="e1", opening=None):
    opening = opening or fakes.make_opening()
    return make_event(
        "OpeningFound",
        opening,
        correlation_id="t-1",
        producer="availability_monitor",
        now=fakes.NOW,
        seq=seq,
    )


# ---- intake --------------------------------------------------------------------------------


def test_intake_starts_a_watch(make):
    orch, agents = make()
    trip = orch.create_trip("t-1")
    assert trip.status == S.INTAKE
    result = orch.handle_intake("t-1", "I want Upper Pines in December")
    assert result.complete
    assert orch.get("t-1").status == S.WATCHING
    assert orch.trip_for_watch("w-1").trip_id == "t-1"
    assert agents.intake.messages == ["I want Upper Pines in December"]


def test_unknown_trip(make):
    orch, _ = make()
    with pytest.raises(Exception, match="no trip"):
        orch.get("nope")


def test_a_booking_email_needs_a_finished_profile(make):
    orch, _ = make()
    orch.create_trip("t-1")
    with pytest.raises(WrongStatus):
        orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)


# ---- OpeningFound -> Notifier --------------------------------------------------------------


def test_an_opening_alerts_the_user_once_and_waits_for_booking(make):
    orch, agents = watching(make)
    applied = orch.handle_event(opening_event())
    assert applied.applied
    trip = orch.get("t-1")
    assert trip.status == S.AWAITING_BOOKING
    assert len(agents.notifier.sent) == 1
    assert agents.notifier.sent[0].link.startswith("https://www.recreation.gov/")
    assert orch.events.types("t-1") == ["OpeningFound", "AlertSent"]


def test_the_same_event_delivered_twice_is_applied_once(make):
    orch, agents = watching(make)
    orch.handle_event(opening_event("e1"))
    again = orch.handle_event(opening_event("e1"))
    assert again.applied is False
    assert again.reason == "duplicate event"
    assert len(agents.notifier.sent) == 1


def test_the_same_opening_seen_on_the_next_poll_never_alerts_twice(make):
    orch, agents = watching(make)
    seen = opening_found_event(fakes.make_opening(), "t-1", fakes.NOW)
    orch.handle_event(seen)
    again = orch.handle_event(
        opening_found_event(
            fakes.make_opening(), "t-1", fakes.NOW + timedelta(minutes=5)
        )
    )
    assert again.applied is False  # same opening, same first_seen_at: the same event id
    assert len(agents.notifier.sent) == 1
    assert orch.events.types("t-1") == ["OpeningFound", "AlertSent"]


def test_a_site_that_is_taken_and_reopens_is_alerted_again(make):
    orch, agents = watching(make)
    orch.handle_event(opening_found_event(fakes.make_opening(), "t-1", fakes.NOW))
    reopened = fakes.make_opening().model_copy(
        update={"first_seen_at": fakes.NOW + timedelta(days=1)}
    )
    second = orch.handle_event(
        opening_found_event(reopened, "t-1", reopened.first_seen_at)
    )
    assert second.applied
    assert len(agents.notifier.sent) == 2


def test_a_second_different_opening_is_alerted_while_still_awaiting_booking(make):
    orch, agents = watching(make)
    orch.handle_event(opening_event("e1", fakes.make_opening(seq=1)))
    second = orch.handle_event(opening_event("e2", fakes.make_opening(seq=2)))
    assert second.applied
    assert len(agents.notifier.sent) == 2
    assert orch.get("t-1").status == S.AWAITING_BOOKING


def test_a_failed_alert_escalates_and_keeps_watching_is_offered(make):
    orch, _agents = watching(make, notifier=StubNotifier(fail=True))
    applied = orch.handle_event(opening_event())
    assert applied.applied is False
    trip = orch.get("t-1")
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.NOTIFY_FAILED
    assert S.WATCHING in trip.escalation.resume_to
    assert "t-1:OpeningFound:e1" not in orch.events
    # nothing says the opening was alerted, so the same opening can be alerted on a later poll
    assert orch.events.types("t-1") == []


def test_an_event_for_an_unknown_watch_is_ignored(make):
    orch, _ = watching(make)
    ghost = fakes.make_opening("w-unknown")
    applied = orch.handle_event(opening_event("e9", ghost))
    assert applied.applied is False
    assert applied.reason == "no trip for this event"


def test_events_in_the_wrong_status_are_ignored(make):
    orch, _ = make()
    orch.create_trip("t-1")  # still in intake: nothing is watching
    orch.get("t-1").watch = fakes.make_watch()
    applied = orch.handle_event(opening_event())
    assert applied.applied is False
    assert "not valid" in applied.reason


def test_polling_the_monitor_turns_openings_into_alerts(make):
    orch, _agents = watching(make, monitor=StubMonitor([fakes.make_opening()]))
    results = orch.poll_availability()
    assert [r.applied for r in results] == [True]
    assert orch.get("t-1").status == S.AWAITING_BOOKING
    assert orch.poll_availability() == []  # nothing is watching any more


def test_polling_does_nothing_with_no_watching_trips(make):
    orch, _agents = make()
    assert orch.poll_availability() == []


class Blocked:
    def poll(self, watches, now):
        raise AvailabilityBlocked("429")


def test_when_recreation_gov_blocks_us_every_watch_pauses_and_the_user_is_told(make):
    orch, _ = watching(make, monitor=Blocked())
    assert orch.poll_availability() == []
    trip = orch.get("t-1")
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.AVAILABILITY_BLOCKED
    orch.resolve_escalation("t-1", TripStatus.WATCHING)
    assert orch.get("t-1").status == S.WATCHING


# ---- stale and internal events -------------------------------------------------------------


def test_a_late_safety_result_for_an_old_revision_cannot_move_the_trip(make):
    orch, _agents = make(reviewer=StubReviewer(["fix it", None]))
    trip = to_plan_ready(orch)
    assert trip.plan.revision == 2
    old = make_event(
        "SafetyChecked",
        fakes.make_safety(fakes.make_plan(revision=1)),
        correlation_id="t-1",
        producer="safety_checker",
        now=fakes.NOW,
        seq="late",
    )
    applied = orch.handle_event(old)
    assert applied.applied is False
    assert applied.reason.startswith("stale")
    assert orch.get("t-1").status == S.PLAN_READY


def test_planning_events_from_outside_are_recorded_by_the_graph_only(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    event = make_event(
        "PlanProposed",
        fakes.make_plan(),
        correlation_id="t-1",
        producer="x",
        now=fakes.NOW,
        seq="x",
    )
    assert orch.handle_event(event).applied is False


# ---- ReservationConfirmed (external) -------------------------------------------------------


def confirmed_event(reservation, seq="rc"):
    return make_event(
        "ReservationConfirmed",
        reservation,
        correlation_id="t-1",
        producer="app",
        now=fakes.NOW,
        seq=seq,
    )


def test_a_fully_confirmed_reservation_event_starts_planning(make):
    orch, _agents = make()
    to_awaiting_confirmation(orch)
    applied = orch.handle_event(confirmed_event(fakes.make_reservation("t-1")))
    assert applied.applied
    trip = orch.get("t-1")
    assert trip.status == S.PLAN_READY
    assert (
        orch.events.types("t-1").count("ReservationConfirmed") == 1
    )  # not announced twice


def test_a_partly_confirmed_reservation_event_cannot_even_be_built(make):
    """The shared Event format (#4) refuses it, so a half-confirmed booking can never reach
    the Orchestrator, let alone start planning."""
    orch, agents = make()
    to_awaiting_confirmation(orch)
    partial = fakes.make_reservation("t-1", confirmed=("site_name",))
    with pytest.raises(ValidationError, match="every field confirmed"):
        confirmed_event(partial)
    assert orch.get("t-1").status == S.AWAITING_CONFIRMATION
    assert agents.planner.requests == []


def test_a_reservation_event_for_another_trip_is_refused(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    applied = orch.handle_event(confirmed_event(fakes.make_reservation("someone-else")))
    assert applied.applied is False


# ---- hikes ---------------------------------------------------------------------------------


def test_start_hike_starts_the_timer_and_the_trip_goes_active(make):
    orch, agents = make()
    to_plan_ready(orch)
    trip = start_on_time(orch)
    assert trip.status == S.HIKE_ACTIVE
    assert agents.checkin.started[REF].status == "pending"
    assert orch.events.types("t-1")[-1] == "HikeStarted"


def test_no_emergency_contact_no_start_hike(make):
    from orchestrator.stubs import StubIntake

    orch, agents = make(intake=StubIntake(contacts=fakes.make_contacts(0)))
    to_plan_ready(orch)
    with pytest.raises(WrongStatus, match="emergency contact"):
        start_on_time(orch)
    assert agents.checkin.started == {}
    assert orch.get("t-1").status == S.PLAN_READY


def test_you_cannot_start_a_hike_that_is_not_in_the_plan(make):
    orch, _ = make()
    to_plan_ready(orch)
    with pytest.raises(WrongStatus, match="not a hike in the current plan"):
        start_on_time(orch, ref="2026-12-04|yose-snow-creek")


def test_you_cannot_start_a_hike_before_the_plan_is_approved(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    with pytest.raises(WrongStatus):
        start_on_time(orch)


def test_the_hike_started_event_starts_the_timer_too(make):
    orch, agents = make()
    to_plan_ready(orch)
    start_on_time_clock(orch)
    check_in = CheckIn(
        trip_id="t-1",
        hike_ref=REF,
        expected_return_at=fakes.NOW + timedelta(hours=3),
        grace_minutes=60,
        status="pending",
        provenance=fakes.prov(),
    )
    event = make_event(
        "HikeStarted",
        check_in,
        correlation_id="t-1",
        producer="app",
        now=fakes.NOW,
        seq="hs",
    )
    assert orch.handle_event(event).applied
    assert orch.get("t-1").status == S.HIKE_ACTIVE
    assert REF in agents.checkin.started


def test_checking_in_returns_to_plan_ready_and_the_last_check_in_completes_the_trip(
    make,
):
    orch, agents = make()
    to_plan_ready(orch)
    start_on_time(orch)
    trip = orch.check_in("t-1", REF)
    assert trip.status == S.COMPLETED  # the stub plan has exactly one hike
    assert agents.checkin.forgotten == ["t-1"]


def test_overdue_moves_the_trip_and_never_waits_for_the_user(make):
    orch, agents = make()
    to_plan_ready(orch)
    start_on_time(orch)
    late = CheckIn(
        trip_id="t-1",
        hike_ref=REF,
        expected_return_at=fakes.NOW,
        grace_minutes=60,
        status="overdue",
        provenance=fakes.prov(),
    )
    agents.checkin.changes = [late]
    results = orch.tick_checkins()
    assert [r.applied for r in results] == [True]
    assert orch.get("t-1").status == S.OVERDUE
    # a late check-in still works and ends the overdue state
    trip = orch.check_in("t-1", REF)
    assert trip.status == S.COMPLETED


def test_ticks_ignore_check_ins_that_did_not_go_late(make):
    orch, agents = make()
    to_plan_ready(orch)
    start_on_time(orch)
    agents.checkin.changes = [agents.checkin.started[REF]]
    assert orch.tick_checkins() == []
    assert orch.get("t-1").status == S.HIKE_ACTIVE


def test_extending_the_return_time_while_overdue_puts_the_hike_back_to_active(make):
    orch, agents = make()
    to_plan_ready(orch)
    start_on_time(orch)
    agents.checkin.changes = [
        CheckIn(
            trip_id="t-1",
            hike_ref=REF,
            expected_return_at=fakes.NOW,
            grace_minutes=60,
            status="overdue",
            provenance=fakes.prov(),
        )
    ]
    orch.tick_checkins()
    trip = orch.extend_return("t-1", REF, fakes.NOW + timedelta(hours=2))
    assert trip.status == S.HIKE_ACTIVE
    assert agents.checkin.started[REF].expected_return_at == fakes.NOW + timedelta(
        hours=2
    )


def test_a_trip_can_be_finished_without_hiking(make):
    orch, _agents = make()
    to_plan_ready(orch)
    assert orch.finish_trip("t-1").status == S.COMPLETED


# ---- privacy -------------------------------------------------------------------------------


def test_finished_trips_delete_their_data(make):
    orch, agents = make()
    to_plan_ready(orch)
    thread = "t-1:1"
    assert (
        orch.graph.checkpointer.get_tuple({"configurable": {"thread_id": thread}})
        is not None
    )
    orch.finish_trip("t-1")
    assert agents.checkin.forgotten == ["t-1"]
    assert (
        orch.graph.checkpointer.get_tuple({"configurable": {"thread_id": thread}})
        is None
    )
    assert orch.get("t-1").pending is None


def test_cancel_is_idempotent_and_cleans_up(make):
    orch, _agents = make()
    to_plan_ready(orch)
    orch.cancel("t-1")
    orch.cancel("t-1")
    assert orch.get("t-1").status == S.CANCELLED


# ---- the whole machine, shaken --------------------------------------------------------------


def _random_session(seed: int) -> None:
    rng = random.Random(seed)
    orch = Orchestrator(
        make_stub_agents(monitor=StubMonitor([fakes.make_opening()])),
        clock=lambda: fakes.NOW,
    )
    orch.create_trip("t-1")
    ops = [
        lambda: orch.handle_intake("t-1", "hi"),
        lambda: orch.poll_availability(),
        lambda: orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL),
        lambda: orch.confirm("t-1", rng.sample(fakes.ALL_FIELDS, rng.randint(0, 6))),
        lambda: orch.confirm("t-1", cancel=rng.random() < 0.1),
        lambda: orch.replan("t-1", "again"),
        lambda: start_on_time(orch),
        lambda: orch.check_in("t-1", REF),
        lambda: orch.extend_return("t-1", REF, fakes.NOW + timedelta(hours=4)),
        lambda: orch.finish_trip("t-1"),
        lambda: orch.tick_checkins(),
        lambda: orch.cancel("t-1") if rng.random() < 0.05 else None,
        lambda: orch.handle_event(opening_event(f"e{rng.randint(0, 3)}")),
    ]
    for _ in range(60):
        try:
            rng.choice(ops)()
        except (WrongStatus, InvalidTransition, KeyError, ValueError):
            pass  # a clean refusal is fine
        trip = orch.get("t-1")
        assert trip.status in TripStatus
        walked = [s for _, s in trip.history]
        for old, new in itertools.pairwise(walked):
            assert can_transition(old, new), (seed, old, new)


@pytest.mark.parametrize("seed", range(40))
def test_random_operations_never_break_the_state_machine(seed):
    """Fuzz: random (often illegal) requests. The only acceptable outcomes are a legal move or
    a clean refusal, and the trip's recorded history must only ever use legal transitions."""
    _random_session(seed)
