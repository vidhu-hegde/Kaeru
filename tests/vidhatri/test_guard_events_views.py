"""Loop guard, event log and triggers, scoped views."""

from __future__ import annotations

import pytest

from orchestrator import fakes, guard
from orchestrator import views as v
from orchestrator.events import EVENT_TRIGGERS, EventLog, make_event, plan_revision_of
from orchestrator.guard import Step
from schemas import Event
from schemas.event import EVENT_PAYLOADS

# ---- loop guard ----------------------------------------------------------------------------


def test_healthy_run_is_not_a_loop():
    steps = [
        Step("trip_planner", "p1"),
        Step("safety_checker", "ok"),
        Step("reviewer", "ok"),
    ]
    assert not guard.check(steps).tripped


def test_a_planner_that_returns_the_same_plan_has_made_no_progress():
    steps = [
        Step("trip_planner", "p1"),
        Step("safety_checker", "flag"),
        Step("trip_planner", "p1"),
    ]
    verdict = guard.check(steps)
    assert verdict.tripped
    assert verdict.reason == "no_progress"


def test_a_planner_that_changes_its_plan_is_progress():
    steps = [
        Step("trip_planner", "p1"),
        Step("safety_checker", "flag"),
        Step("trip_planner", "p2"),
    ]
    assert not guard.check(steps).tripped


def test_two_agents_passing_work_back_and_forth_are_stopped():
    """A -> B -> A -> B ... with nothing changing is a ping-pong, whichever agents they are."""
    a, b = Step("agent_a", "same"), Step("agent_b", "same")
    steps = [a, b] * guard.PING_PONG_CYCLES
    verdict = guard.check(steps)
    assert verdict.tripped
    assert verdict.reason == "ping_pong"


def test_alternating_agents_that_keep_changing_are_not_a_ping_pong():
    steps = []
    for i in range(guard.PING_PONG_CYCLES):
        steps += [Step("agent_a", f"a{i}"), Step("agent_b", f"b{i}")]
    assert not guard.check(steps).tripped


def test_total_step_cap():
    steps = [Step(f"agent_{i % 5}", f"print-{i}") for i in range(guard.MAX_STEPS + 1)]
    assert guard.check(steps) == guard.GuardVerdict(True, "too_many_steps")


def test_plan_fingerprint_ignores_revision_and_provenance_but_not_content():
    one = fakes.make_plan(revision=1)
    two = fakes.make_plan(revision=2)
    other_trail = fakes.make_plan(revision=1, trail_index=1)
    later = fakes.make_plan(revision=1, start_hour=11)
    assert guard.plan_fingerprint(one) == guard.plan_fingerprint(two)
    assert guard.plan_fingerprint(one) != guard.plan_fingerprint(other_trail)
    assert guard.plan_fingerprint(one) != guard.plan_fingerprint(later)


def test_limits_match_the_proposal():
    from schemas import MAX_SEND_BACKS

    assert guard.MAX_SEND_BACKS == MAX_SEND_BACKS == 3


# ---- events --------------------------------------------------------------------------------


def test_every_shared_event_type_has_a_trigger():
    assert set(EVENT_TRIGGERS) == set(EVENT_PAYLOADS)


def test_planning_starts_only_after_the_user_confirms():
    from orchestrator import TripStatus as S

    assert S.PLANNING not in EVENT_TRIGGERS["ReservationConfirmed"].valid_in
    assert EVENT_TRIGGERS["ReservationConfirmed"].valid_in == {
        S.AWAITING_CONFIRMATION,
        S.ESCALATED,
    }


def _event(seq="1", correlation="t-1"):
    return make_event(
        "OpeningFound",
        fakes.make_opening(),
        correlation_id=correlation,
        producer="availability_monitor",
        now=fakes.NOW,
        seq=seq,
    )


def test_make_event_is_a_valid_shared_event_with_a_deterministic_id():
    event = _event()
    assert isinstance(event, Event)
    assert event.event_id == "t-1:OpeningFound:1"
    assert _event().event_id == event.event_id


def test_event_log_applies_each_event_once():
    log = EventLog()
    assert log.append(_event("1")) is True
    assert log.append(_event("1")) is False
    assert log.append(_event("2")) is True
    assert len(log) == 2
    assert log.types("t-1") == ["OpeningFound", "OpeningFound"]
    assert log.types("other") == []


def test_event_log_remove():
    log = EventLog()
    log.append(_event("1"))
    log.remove("t-1:OpeningFound:1")
    assert len(log) == 0


def test_plan_revision_of():
    plan = fakes.make_plan(revision=3)
    safety = fakes.make_safety(plan)
    ev = make_event(
        "SafetyChecked",
        safety,
        correlation_id="t-1",
        producer="s",
        now=fakes.NOW,
        seq=1,
    )
    assert plan_revision_of(ev) == 3
    assert plan_revision_of(_event()) is None


# ---- scoped views --------------------------------------------------------------------------

FORBIDDEN_EVERYWHERE = {
    "phone",
    "email",
    "latitude",
    "longitude",
    "lat",
    "lon",
    "gps",
    "location",
}


def _all_view_classes():
    return [
        v.NotifierView,
        v.ReaderView,
        v.PlannerView,
        v.SafetyExplainerView,
        v.ReviewerView,
    ]


@pytest.mark.parametrize("cls", _all_view_classes())
def test_no_view_carries_phone_email_or_location(cls):
    assert not (set(cls.model_fields) & FORBIDDEN_EVERYWHERE)


def test_the_notifier_sees_the_opening_and_the_nickname_only():
    """CLAUDE.md: the Notifier's LLM sees the Opening and the watch nickname, never contacts,
    health or fitness data, or location."""
    assert set(v.NotifierView.model_fields) == {
        "opening_id",
        "campground_name",
        "site_name",
        "start_date",
        "end_date",
        "nights",
        "watch_nickname",
    }
    view = v.notifier_view(fakes.make_opening(), fakes.make_watch())
    text = view.model_dump_json()
    assert "December pines trip" in text
    for secret in ("contact", "fitness", "user-1", "Mom"):
        assert secret not in text


def test_the_reader_sees_only_the_email_text():
    assert set(v.ReaderView.model_fields) == {"email_text"}


def test_the_planner_sees_fitness_but_never_contacts():
    profile = fakes.make_profile()
    view = v.planner_view("t-1", 1, fakes.make_reservation(), profile, (), ())
    text = view.model_dump_json()
    assert "moderate" in text
    assert "contact" not in text
    assert "Mom" not in text
    assert "contacts" not in v.PlannerView.model_fields


def test_the_safety_explainer_sees_only_failed_rules():
    plan = fakes.make_plan()
    view = v.safety_explainer_view(fakes.make_safety(plan, flag=("storm_window",)))
    assert view.failed_rules == ("storm_window",)
    assert set(view.rule_values) == {"storm_window"}


def test_the_reviewer_sees_plan_dates_and_safety_status():
    plan = fakes.make_plan()
    view = v.reviewer_view(plan, fakes.make_reservation(), fakes.make_safety(plan))
    assert view.safety_status == "pass"
    assert "party_size" not in v.ReviewerView.model_fields


def test_token_estimate_is_positive_and_grows_with_content():
    small = v.reader_view("hi")
    large = v.reader_view("x" * 4000)
    assert 1 <= v.estimate_tokens(small) < v.estimate_tokens(large)
