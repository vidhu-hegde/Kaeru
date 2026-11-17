"""Fixes found while reviewing the real agents (#44 to #48): what the user sees when no hike is
safe, notes shown beside a passing plan, and a reopened campsite alerting again."""

from __future__ import annotations

from datetime import timedelta

from orch_helpers import to_plan_ready

from orchestrator import EscalationReason, TripStatus, fakes
from orchestrator.agents import NoSafeHikes, is_no_safe_hikes
from orchestrator.plan_notes import plan_notes
from orchestrator.stubs import StubNotifier
from schemas import RuleResult, SafetyResult

S = TripStatus


class _Planner:
    def __init__(self, error: Exception) -> None:
        self.error = error

    def plan(self, request):
        raise self.error


def _escalated(make, error):
    orch, agents = make(planner=_Planner(error))
    return orch, agents, to_plan_ready(orch)


def test_no_safe_hikes_is_an_answer_for_the_user_not_a_crash(make):
    _, _agents, trip = _escalated(make, NoSafeHikes("nothing is safe"))
    assert trip.status == S.ESCALATED
    assert trip.escalation.reason == EscalationReason.NO_SAFE_HIKES
    assert "Try other dates" in trip.escalation.message
    assert S.PLANNING in trip.escalation.resume_to


def test_the_real_planners_own_no_safe_hikes_class_is_recognised_by_name(make):
    class NoSafeHikes(ValueError):  # what agents.planner raises
        pass

    _, _, trip = _escalated(make, NoSafeHikes("We couldn't find a hike"))
    assert trip.escalation.reason == EscalationReason.NO_SAFE_HIKES


def test_the_planner_modules_real_no_safe_hikes_is_recognised():
    """Import the real class, so renaming or moving it fails this test instead of quietly turning
    'no safe hikes' back into a generic agent error."""
    from agents.planner import NoSafeHikes as PlannerNoSafeHikes

    assert is_no_safe_hikes(PlannerNoSafeHikes("We couldn't find a hike"))


def test_any_other_planner_error_is_still_an_agent_error(make):
    _, _, trip = _escalated(make, RuntimeError("boom"))
    assert trip.escalation.reason == EscalationReason.AGENT_ERROR


def _icy_result(plan) -> SafetyResult:
    hike = plan.days[0].hikes[0]
    values = {
        "warning": "icy_footing",
        "date": plan.days[0].date.isoformat(),
        "trail_id": hike.trail_id,
        "month": "December",
        "fitness_level": "beginner",
    }
    return SafetyResult(
        trip_id=plan.trip_id,
        plan_revision=plan.revision,
        status="pass",
        rule_results=(RuleResult(rule_id="icy", passed=True, values=values),),
        provenance=fakes.prov("fake safety"),
    )


def test_a_passing_plan_with_a_warning_shows_the_note_with_the_trail_name():
    plan = fakes.make_plan()
    text = plan_notes(_icy_result(plan), plan)
    assert plan.days[0].hikes[0].name in text
    assert "traction spikes" in text and "extra care" in text


def test_no_warning_means_no_note(make):
    orch, _ = make()
    to_plan_ready(orch)
    assert orch.plan_notes("t-1") is None
    assert plan_notes(None, None) is None


def test_a_reopened_site_is_a_new_alert_but_the_same_opening_is_not_sent_twice():
    notifier, watch = StubNotifier(), fakes.make_watch()
    opening = fakes.make_opening()
    first = notifier.notify_opening(opening, watch, fakes.NOW)
    again = notifier.notify_opening(opening, watch, fakes.NOW)
    reopened = opening.model_copy(
        update={"first_seen_at": fakes.NOW + timedelta(hours=3)}
    )
    third = notifier.notify_opening(reopened, watch, fakes.NOW)
    assert first.idempotency_key == again.idempotency_key
    assert third.idempotency_key != first.idempotency_key
