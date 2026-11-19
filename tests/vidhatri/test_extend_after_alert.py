"""Once the emergency contacts have been sent an alert, the return time can no longer move: the page
must not offer the button, and a call that comes anyway gets a plain 409, not a crash."""

from __future__ import annotations

from datetime import timedelta

import pytest
from orch_helpers import REF, start_on_time, to_plan_ready
from test_checkpoint_and_real_agents import at, real_checkin_orch

from orchestrator import TripStatus
from orchestrator.api_view import allowed_actions, can_extend_return
from orchestrator.service import WrongStatus

S = TripStatus


def _hike():
    orch, _, monitor, sink = real_checkin_orch()
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    return orch, monitor, sink, expected


def _tick_to(orch, expected, minutes):
    at(orch, expected + timedelta(minutes=minutes))
    orch.tick_checkins()
    return orch.get("t-1")


def test_a_running_hike_offers_extend_return():
    orch, *_ = _hike()
    assert "extend_return" in allowed_actions(orch.get("t-1"))


def test_overdue_but_not_yet_alerted_still_offers_it():
    orch, _, sink, expected = _hike()
    trip = _tick_to(
        orch, expected, 1
    )  # past the return time: only the hiker is reminded
    assert trip.status == S.OVERDUE and trip.check_ins[REF].status == "overdue"
    assert [m.kind for m in sink.messages] == ["checkin_reminder"]
    assert "extend_return" in allowed_actions(trip)
    later = expected + timedelta(hours=2)
    at(orch, expected + timedelta(minutes=2))
    assert orch.extend_return("t-1", REF, later).status == S.HIKE_ACTIVE


def test_once_contacts_are_alerted_the_button_goes_and_i_am_back_stays():
    orch, _, sink, expected = _hike()
    trip = _tick_to(orch, expected, 61)
    assert [m.kind for m in sink.messages][-1] == "late_hiker"
    assert trip.check_ins[REF].status == "escalated"
    assert not can_extend_return(trip)
    assert allowed_actions(trip) == ["check_in"]


def test_a_late_extend_call_is_a_plain_409_not_a_crash():
    orch, monitor, _, expected = _hike()
    _tick_to(orch, expected, 61)
    with pytest.raises(WrongStatus, match="I'm back"):
        orch.extend_return("t-1", REF, expected + timedelta(hours=3))
    assert monitor.store.get(f"t-1|{REF}").status == "escalated"  # nothing changed


def test_a_hike_that_is_over_offers_nothing_to_extend():
    orch, _, _, expected = _hike()
    _tick_to(orch, expected, 61)
    at(orch, expected + timedelta(minutes=70))
    trip = orch.check_in("t-1", REF)
    assert trip.status == S.COMPLETED
    assert "extend_return" not in allowed_actions(trip)
