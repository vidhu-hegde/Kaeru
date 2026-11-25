"""Sahana's real Intake agent behind the Orchestrator's port, with the shared formats."""

from __future__ import annotations

import sys
from pathlib import Path

from agents.intake import InMemoryStore, IntakeAgent
from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.stores import InMemoryUserStore, trip_to_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sahana"))
from test_intake_agent import BOOKED_TRIP, WATCH_TRIP

S = TripStatus


def _orch(users=None):
    intake = IntakeAgent(store=InMemoryStore(), clock=lambda: fakes.NOW)
    agents = make_stub_agents(intake=intake)
    return Orchestrator(agents, clock=lambda: fakes.NOW, users=users), intake


def _chat(orch, trip_id, answers):
    orch.handle_intake(trip_id, "hello")
    result = None
    for _, value in answers:
        result = orch.handle_intake(trip_id, value)
    return orch.handle_intake(trip_id, "save") if result else result


def test_a_watch_trip_ends_up_watching_with_the_users_own_id():
    users = InMemoryUserStore()
    orch, _ = _orch(users)
    orch.create_trip("t-1", user_id="user-7")
    result = _chat(orch, "t-1", WATCH_TRIP)
    trip = orch.get("t-1")
    assert result.complete
    assert trip.status == S.WATCHING
    assert trip.profile.user_id == "user-7"  # Intake was told who the user is
    assert trip.watch is not None


def test_the_trip_holds_emergency_contact_ids_and_the_user_store_holds_the_phone_numbers():
    users = InMemoryUserStore()
    orch, _ = _orch(users)
    orch.create_trip("t-1", user_id="user-7")
    _chat(orch, "t-1", WATCH_TRIP)
    trip = orch.get("t-1")
    assert [c.name for c in trip.contacts] == ["Sam"]
    saved = trip_to_json(trip)
    assert "415" not in saved and "555" not in saved and "@example.com" not in saved
    assert {c.role for c in users.contacts("user-7")} == {"self", "emergency"}
    assert any(c.phone and "415" in c.phone for c in users.contacts("user-7"))


def test_a_user_who_already_booked_waits_for_the_booking_email():
    orch, _ = _orch()
    orch.create_trip("t-1", user_id="user-7")
    result = _chat(orch, "t-1", BOOKED_TRIP)
    assert result.has_booking
    trip = orch.get("t-1")
    # Not stuck in intake: the page offers the paste box in this status.
    assert trip.status == S.AWAITING_BOOKING and trip.watch is None
    orch.submit_booking_email(
        "t-1", fakes.BOOKING_EMAIL
    )  # the profile is enough to go on
    assert orch.get("t-1").status == S.AWAITING_CONFIRMATION
