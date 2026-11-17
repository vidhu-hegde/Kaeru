"""Which buttons the web app may offer: the TripView's `allowed_actions`."""

from __future__ import annotations

import pytest
from orch_helpers import REF, to_awaiting_confirmation, to_plan_ready

from orchestrator import TripStatus, WrongStatus
from orchestrator.api_view import _ACTIONS, allowed_actions, trip_view
from orchestrator.models import Profile

S = TripStatus


def test_every_status_has_an_entry():
    assert set(_ACTIONS) == set(TripStatus)


def test_the_confirmation_step_offers_confirm(make):
    orch, _ = make()
    trip = to_awaiting_confirmation(orch)
    assert allowed_actions(trip) == ["confirm", "cancel"]


def test_an_approved_plan_offers_start_hike(make):
    orch, _ = make()
    trip = to_plan_ready(orch)
    assert allowed_actions(trip) == ["start_hike", "replan", "finish", "cancel"]


def test_no_emergency_contact_means_no_start_hike(make):
    orch, _ = make()
    trip = to_plan_ready(orch)
    trip.profile = Profile(**{**trip.profile.model_dump(), "contacts": ()})
    assert "start_hike" not in allowed_actions(trip)
    with pytest.raises(WrongStatus):
        orch.start_hike("t-1", REF)  # the service agrees with the view


def test_a_running_hike_offers_check_in_and_never_cancel(make):
    orch, _ = make()
    to_plan_ready(orch)
    trip = orch.start_hike("t-1", REF)
    assert allowed_actions(trip) == ["check_in", "extend_return"]


def test_cancelling_during_a_hike_is_refused_because_it_would_stop_the_late_alert(make):
    orch, agents = make()
    to_plan_ready(orch)
    orch.start_hike("t-1", REF)
    with pytest.raises(WrongStatus, match="I'm back"):
        orch.cancel("t-1")
    assert orch.get("t-1").status == S.HIKE_ACTIVE
    assert agents.checkin.forgotten == []  # the timer is still running


def test_a_finished_trip_offers_nothing(make):
    orch, _ = make()
    to_plan_ready(orch)
    orch.start_hike("t-1", REF)
    trip = orch.check_in("t-1", REF)
    assert trip.status == S.COMPLETED
    assert allowed_actions(trip) == []


def test_the_view_has_no_phone_number_or_email(make):
    orch, _ = make()
    trip = to_plan_ready(orch)
    text = str(trip_view(trip))
    assert "phone" not in text.lower() and "@" not in text
