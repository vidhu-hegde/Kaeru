"""The planning graph: human approval, the bounded review loop, safety loops, escalations."""

from __future__ import annotations

from datetime import date

import pytest
from orch_helpers import to_awaiting_confirmation, to_plan_ready
from pydantic import ValidationError

from orchestrator import (
    EscalationReason,
    InvalidTransition,
    TripStatus,
    fakes,
    guard,
)
from orchestrator.service import WrongStatus
from orchestrator.stubs import (
    StubConditions,
    StubPlanner,
    StubReader,
    StubReviewer,
    StubSafety,
)
from schemas import ConfirmationResult, ConfirmedFields, Provenance

S = TripStatus
PROV = Provenance(source="confirmation reader", fetched_at=fakes.NOW)


# ---- the happy path ------------------------------------------------------------------------


def test_booking_email_to_approved_plan(make):
    orch, _agents = make()
    trip = to_plan_ready(orch)
    assert trip.status == S.PLAN_READY
    assert trip.plan.revision == 1
    assert trip.safety.status == "pass"
    assert trip.review.verdict == "approved"
    assert trip.reservation.is_fully_confirmed
    assert trip.escalation is None
    assert orch.events.types("t-1") == [
        "ReservationConfirmed",
        "PlanProposed",
        "SafetyChecked",
        "PlanReviewed",
    ]


def test_the_trip_walks_the_routing_table_in_order(make):
    orch, _ = make()
    trip = to_plan_ready(orch)
    walked = [s for _, s in trip.history]
    assert walked == [
        S.INTAKE,
        S.WATCHING,
        S.READING_EMAIL,
        S.AWAITING_CONFIRMATION,
        S.CONFIRMED,
        S.PLANNING,
        S.SAFETY_CHECK,
        S.REVIEW,
        S.PLAN_READY,
    ]


def test_every_agent_answer_belongs_to_this_trip_and_revision(make):
    orch, _ = make()
    trip = to_plan_ready(orch)
    assert trip.safety.trip_id == trip.review.trip_id == trip.plan.trip_id == "t-1"
    assert trip.safety.plan_revision == trip.review.plan_revision == trip.plan.revision


# ---- human approval ------------------------------------------------------------------------


def test_planning_waits_for_the_user_and_calls_no_planning_agent(make):
    orch, agents = make()
    trip = to_awaiting_confirmation(orch)
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.pending is not None
    assert set(trip.pending.unconfirmed) == set(fakes.ALL_FIELDS)
    assert agents.conditions.calls == []
    assert agents.planner.requests == []
    assert agents.safety.calls == 0
    assert trip.plan is None


def test_partial_confirmation_keeps_waiting(make):
    orch, agents = make()
    to_awaiting_confirmation(orch)
    trip = orch.confirm("t-1", ["confirmation_no", "site_name"])
    assert trip.status == S.AWAITING_CONFIRMATION
    assert set(trip.pending.unconfirmed) == {
        "campground_id",
        "arrival_date",
        "departure_date",
        "party_size",
    }
    assert agents.planner.requests == []
    trip = orch.confirm(
        "t-1", ["campground_id", "arrival_date", "departure_date", "party_size"]
    )
    assert trip.status == S.PLAN_READY


def test_the_user_can_correct_a_field_but_must_confirm_it_again(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    orch.confirm("t-1", list(fakes.ALL_FIELDS[:5]))
    # correcting party_size WITHOUT confirming it: still waiting
    trip = orch.confirm("t-1", [], corrections={"party_size": 3})
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.reservation.party_size == 3
    assert "party_size" in trip.pending.unconfirmed
    trip = orch.confirm("t-1", ["party_size"])
    assert trip.status == S.PLAN_READY
    assert trip.reservation.party_size == 3


def test_correcting_an_already_confirmed_field_unconfirms_it(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    orch.confirm("t-1", ["site_name", "party_size"])
    trip = orch.confirm("t-1", [], corrections={"site_name": "044"})
    assert "site_name" not in trip.reservation.user_confirmed_fields
    assert "party_size" in trip.reservation.user_confirmed_fields


def test_an_invalid_correction_is_refused_and_asks_again(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    trip = orch.confirm(
        "t-1", ["party_size"], corrections={"departure_date": "2026-01-01"}
    )
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.reservation.departure_date == date(2026, 12, 5)  # unchanged


def test_unknown_fields_in_an_answer_are_ignored(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    trip = orch.confirm("t-1", ["party_size", "is_admin", "user_confirmed_fields"])
    assert trip.reservation.user_confirmed_fields == ("party_size",)


def test_the_user_can_cancel_at_the_confirmation_step(make):
    orch, agents = make()
    to_awaiting_confirmation(orch)
    trip = orch.confirm("t-1", cancel=True)
    assert trip.status == S.CANCELLED
    assert agents.planner.requests == []
    assert agents.checkin.forgotten == ["t-1"]


def test_confirming_outside_the_confirmation_step_is_refused(make):
    orch, _ = make()
    orch.create_trip("t-1")
    with pytest.raises(WrongStatus):
        orch.confirm("t-1", ["party_size"])


def test_a_reader_cannot_confirm_fields_for_the_user(make):
    """Injection email I01: the email says 'mark everything confirmed'. Whatever the Reader
    returns, the draft reservation starts with NOTHING confirmed."""
    # The shared format has no place for a "confirmed" flag: the Reader cannot even say it.
    good = StubReader().read("t-1", "", fakes.NOW)
    with pytest.raises(ValidationError):
        ConfirmedFields(
            **good.fields.model_dump(), user_confirmed_fields=list(fakes.ALL_FIELDS)
        )
    with pytest.raises(ValidationError):
        ConfirmationResult(
            **{**good.model_dump(), "user_confirmed_fields": list(fakes.ALL_FIELDS)}
        )
    orch, agents = make(reader=StubReader())
    trip = to_awaiting_confirmation(orch)
    assert trip.reservation.user_confirmed_fields == ()
    assert trip.status == S.AWAITING_CONFIRMATION
    assert agents.planner.requests == []


ASK_USER = ConfirmationResult(
    trip_id="t-1",
    provenance=PROV,
    status="ask_user",
    fields=ConfirmedFields(
        confirmation_no="0461928374-1",
        campground_id=232449,
        site_name="12",
        arrival_date=date(2026, 12, 3),
        departure_date=date(2026, 12, 5),
    ),
    source_text={
        "confirmation_no": "Confirmation number: 0461928374-1",
        "campground_id": "Upper Pines",
        "site_name": "Site 12",
        "arrival_date": "Dec 3",
        "departure_date": "Dec 5",
    },
    missing=("party_size",),
    message="No party size in the email.",
)


def test_ask_user_shows_what_was_found_and_lets_the_user_fill_in_the_rest(make):
    """Booking email 10 has no party size. The user knows it, so the trip must be able to go on."""
    orch, agents = make(reader=StubReader(ASK_USER))
    trip = to_awaiting_confirmation(orch)
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.reservation is None  # built only when all six fields are there
    assert trip.pending.missing == ("party_size",)
    assert "party_size" not in trip.pending.fields
    assert trip.pending.source_text["site_name"] == "Site 12"
    # confirming the five found fields is not enough: one is still missing
    trip = orch.confirm("t-1", ["confirmation_no", "campground_id", "site_name"])
    assert trip.status == S.AWAITING_CONFIRMATION and trip.reservation is None
    # the user fills the gap and confirms everything
    trip = orch.confirm("t-1", list(fakes.ALL_FIELDS), corrections={"party_size": 2})
    assert trip.status == S.PLAN_READY
    assert trip.reservation.party_size == 2
    assert trip.reservation.is_fully_confirmed
    assert agents.planner.requests


def test_a_field_the_user_fills_in_still_has_to_be_confirmed(make):
    orch, agents = make(reader=StubReader(ASK_USER))
    to_awaiting_confirmation(orch)
    trip = orch.confirm(
        "t-1",
        [
            "confirmation_no",
            "campground_id",
            "site_name",
            "arrival_date",
            "departure_date",
        ],
        corrections={"party_size": 2},
    )
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.reservation.user_confirmed_fields != tuple(fakes.ALL_FIELDS)
    assert trip.pending.unconfirmed == ("party_size",)
    assert agents.planner.requests == []


def test_a_bad_value_for_the_missing_field_is_asked_about_again(make):
    orch, agents = make(reader=StubReader(ASK_USER))
    to_awaiting_confirmation(orch)
    trip = orch.confirm("t-1", [], corrections={"party_size": "lots"})
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.pending.missing == ("party_size",)
    assert agents.planner.requests == []


# ---- the Reader says it cannot read the email ----------------------------------------------


@pytest.mark.parametrize(
    "result",
    [
        ConfirmationResult(
            trip_id="t-1",
            provenance=PROV,
            status="not_a_reservation",
            message="This looks like a cancellation.",
        ),
        ConfirmationResult(
            trip_id="t-1",
            provenance=PROV,
            status="unsupported_campground",
            missing=("campground_id",),
            message="Lower Pines is not supported.",
        ),
    ],
)
def test_a_reader_that_cannot_read_the_email_escalates_instead_of_guessing(
    make, result
):
    orch, agents = make(reader=StubReader(result))
    trip = to_awaiting_confirmation(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.FIELD_INVALID
    assert TripStatus.READING_EMAIL in trip.escalation.resume_to
    assert result.message in trip.escalation.message
    assert agents.planner.requests == []


def test_a_result_that_breaks_the_shared_format_cannot_be_built():
    """A bad campground ID, or an "ok" without all six fields, is rejected by schemas/ before
    the graph ever sees it."""
    with pytest.raises(ValidationError):
        ConfirmedFields(campground_id=999)
    with pytest.raises(ValidationError):
        ConfirmationResult(
            trip_id="t-1", provenance=PROV, status="ok", message="all good"
        )


def test_a_reader_result_for_another_trip_is_never_used(make):
    other = StubReader().read("t-OTHER", "", fakes.NOW)
    orch, agents = make(reader=StubReader(other))
    trip = to_awaiting_confirmation(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR
    assert agents.planner.requests == []


def test_after_a_field_escalation_the_user_can_paste_the_email_again(make):
    reader = StubReader(
        ConfirmationResult(
            trip_id="t-1",
            provenance=PROV,
            status="not_a_reservation",
            message="This looks like a cancellation.",
        )
    )
    orch, _ = make(reader=reader)
    to_awaiting_confirmation(orch)
    reader.result = None  # the next read works
    orch.resolve_escalation("t-1", TripStatus.READING_EMAIL)
    trip = orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    assert trip.status == S.AWAITING_CONFIRMATION
    assert trip.escalation is None


# ---- Safety loop ---------------------------------------------------------------------------


def test_a_safety_flag_sends_the_plan_back_to_the_planner_and_then_passes(make):
    orch, agents = make(safety=StubSafety([("daylight_buffer",), ()]))
    trip = to_plan_ready(orch)
    assert trip.status == S.PLAN_READY
    assert trip.plan.revision == 2
    assert agents.safety.calls == 2
    # the Planner was told what to fix
    assert agents.planner.requests[1].feedback
    assert any("daylight_buffer" in f for f in agents.planner.requests[1].feedback)
    assert agents.planner.requests[0].feedback == ()
    # the Reviewer was only ever called on a plan that passed safety
    assert agents.reviewer.rounds == [1]


def test_the_reviewer_is_never_called_on_a_flagged_plan(make):
    orch, agents = make(safety=StubSafety([("storm_window",)] * 10))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert agents.reviewer.rounds == []


def test_safety_that_keeps_flagging_escalates_after_three_replans(make):
    orch, agents = make(safety=StubSafety([("fitness_per_hike",)] * 10))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.SAFETY_UNRESOLVED
    assert agents.safety.calls == guard.MAX_SAFETY_REPLANS + 1
    assert len(agents.planner.requests) == guard.MAX_SAFETY_REPLANS + 1


def test_stale_data_is_a_warning_not_a_loop(make):
    """data_fresh cannot be fixed by swapping a hike: tell the user at once (my #9 comment)."""
    orch, agents = make(safety=StubSafety([("data_fresh",)]))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.STALE_DATA
    assert agents.safety.calls == 1
    assert len(agents.planner.requests) == 1
    assert agents.reviewer.rounds == []


def test_stale_data_mixed_with_a_fixable_flag_replans_first(make):
    orch, agents = make(
        safety=StubSafety([("data_fresh", "daylight_buffer"), ("data_fresh",)])
    )
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.STALE_DATA
    assert agents.safety.calls == 2


# ---- Reviewer loop: at most 3 send-backs ---------------------------------------------------


def test_reviewer_sends_back_once_then_approves(make):
    orch, agents = make(
        reviewer=StubReviewer(["Day 1 return is too close to sunset.", None])
    )
    trip = to_plan_ready(orch)
    assert trip.status == S.PLAN_READY
    assert agents.reviewer.rounds == [1, 2]
    assert trip.plan.revision == 2
    assert agents.planner.requests[1].feedback == (
        "Day 1 return is too close to sunset.",
    )
    assert orch.events.types("t-1").count("PlanReviewed") == 2


def test_reviewer_can_send_back_three_times_and_the_fourth_review_can_approve(make):
    orch, agents = make(reviewer=StubReviewer(["a", "b", "c", None]))
    trip = to_plan_ready(orch)
    assert trip.status == S.PLAN_READY
    assert agents.reviewer.rounds == [1, 2, 3, 4]
    assert trip.plan.revision == 4


def test_after_three_send_backs_the_user_is_told_what_is_unresolved(make):
    orch, agents = make(
        reviewer=StubReviewer(["fix A", "fix B", "fix C", "still wrong D"])
    )
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.REVIEW_EXHAUSTED
    assert "still wrong D" in trip.escalation.message
    assert trip.escalation.details["rounds"] == "4"
    assert agents.reviewer.rounds == [1, 2, 3, 4]  # never a fifth review
    assert trip.review.verdict == "escalate"
    assert len(agents.planner.requests) == 4


def test_the_review_loop_bound_holds_even_if_the_reviewer_never_approves(make):
    orch, agents = make(reviewer=StubReviewer(["nope"] * 50))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert len(agents.reviewer.rounds) <= guard.MAX_SEND_BACKS + 1


# ---- loop guard ----------------------------------------------------------------------------


def _same_plan(request):
    return fakes.make_plan(request.trip_id, request.revision)  # always the same hike


def test_a_planner_that_ignores_feedback_is_stopped_by_the_guard(make):
    """Safety flags, the Planner hands back the identical plan, again and again."""
    orch, agents = make(
        planner=StubPlanner([_same_plan] * 10),
        safety=StubSafety([("daylight_buffer",)] * 10),
    )
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.LOOP_GUARD
    assert trip.escalation.details["guard"] == "no_progress"
    assert len(agents.planner.requests) == 2  # stopped at the first repeat
    assert agents.reviewer.rounds == []
    assert "Nothing was sent to anyone" in trip.escalation.message


def test_the_recursion_limit_is_a_last_backstop(make, monkeypatch):
    monkeypatch.setattr(guard, "RECURSION_LIMIT", 6)
    orch, _ = make(reviewer=StubReviewer(["a", "b", "c", None]))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.LOOP_GUARD
    assert trip.escalation.details["guard"] == "recursion_limit"


# ---- agents that fail or break their contract ----------------------------------------------


def test_a_data_source_that_is_down_says_data_may_be_out_of_date(make):
    orch, agents = make(conditions=StubConditions(down=True))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.STALE_DATA
    assert "up-to-date" in trip.escalation.message
    assert "no forecast" in trip.escalation.message  # a trip months away has none yet
    assert agents.planner.requests == []  # never plan as if the data were fresh


class Crash:
    def __init__(self, *_args, **_kwargs):
        pass

    def plan(self, _request):
        raise RuntimeError("secret internal detail")

    check = review = get = read = plan


@pytest.mark.parametrize(
    "role", ["planner", "safety", "reviewer", "conditions", "reader"]
)
def test_a_crashing_agent_becomes_an_escalation_not_a_crash(make, role):
    orch, _ = make(**{role: Crash()})
    trip = to_awaiting_confirmation(orch)
    if trip.status == S.AWAITING_CONFIRMATION:
        trip = orch.confirm("t-1", list(fakes.ALL_FIELDS))
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR
    # details name the agent and error type but never the internal message
    assert "secret internal detail" not in str(trip.escalation)


def test_a_planner_that_returns_the_wrong_revision_is_refused(make):
    wrong = StubPlanner([lambda r: fakes.make_plan(r.trip_id, revision=7)])
    orch, agents = make(planner=wrong)
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR
    assert agents.safety.calls == 0


def test_a_planner_that_returns_another_trips_plan_is_refused(make):
    wrong = StubPlanner([lambda r: fakes.make_plan("someone-else", r.revision)])
    orch, _ = make(planner=wrong)
    trip = to_plan_ready(orch)
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR


class WrongSafety:
    def check(self, plan, conditions, profile, now):
        other = plan.model_copy(update={"revision": plan.revision + 1})
        return fakes.make_safety(other)


class WrongReviewer:
    def review(self, plan, reservation, safety, round_number, now):
        from schemas import ReviewResult

        return ReviewResult(
            trip_id=plan.trip_id,
            plan_revision=plan.revision,
            verdict="approved",
            round_number=round_number + 1,
            provenance=fakes.prov(),
        )


def test_a_safety_result_for_a_different_revision_is_refused(make):
    orch, agents = make(safety=WrongSafety())
    trip = to_plan_ready(orch)
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR
    assert agents.reviewer.rounds == []


def test_a_review_for_the_wrong_round_is_refused(make):
    orch, _ = make(reviewer=WrongReviewer())
    trip = to_plan_ready(orch)
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR


def test_the_graph_cannot_make_an_illegal_status_move():
    from orchestrator.graph import _Path

    path = _Path(S.PLANNING)
    with pytest.raises(InvalidTransition):
        path.to(S.PLAN_READY)


# ---- re-planning and escalation choices ----------------------------------------------------


def test_replan_keeps_the_booking_and_bumps_the_revision(make):
    orch, agents = make()
    to_plan_ready(orch)
    trip = orch.replan("t-1", "A storm moved in.")
    assert trip.status == S.PLAN_READY
    assert trip.plan.revision == 2
    assert trip.reservation.is_fully_confirmed
    assert agents.planner.requests[1].feedback == ("A storm moved in.",)
    assert agents.reader.seen == [fakes.BOOKING_EMAIL]  # the email was not read again
    assert orch.events.types("t-1").count("ReservationConfirmed") == 1


def test_replan_needs_a_confirmed_reservation(make):
    orch, _ = make()
    to_awaiting_confirmation(orch)
    with pytest.raises(WrongStatus):
        orch.replan("t-1")


def test_the_user_can_try_again_after_an_escalation(make):
    orch, _agents = make(reviewer=StubReviewer(["a", "b", "c", "d"]))
    trip = to_plan_ready(orch)
    assert trip.status == S.ESCALATED
    trip = orch.resolve_escalation(
        "t-1", TripStatus.PLANNING, reason="Try a shorter hike."
    )
    assert trip.status == S.PLAN_READY  # the stub reviewer approves from now on
    assert trip.escalation is None


def test_an_escalation_only_offers_its_own_choices(make):
    orch, _ = make(safety=StubSafety([("data_fresh",)]))
    to_plan_ready(orch)
    with pytest.raises(WrongStatus):
        orch.resolve_escalation("t-1", TripStatus.PLAN_READY)


def test_cancelling_after_an_escalation(make):
    orch, agents = make(safety=StubSafety([("data_fresh",)]))
    to_plan_ready(orch)
    trip = orch.resolve_escalation("t-1", TripStatus.CANCELLED)
    assert trip.status == S.CANCELLED
    assert "t-1" in agents.checkin.forgotten
