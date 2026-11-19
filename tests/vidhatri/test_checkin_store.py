"""The Check-in Monitor's Postgres store: a server restart in the middle of a hike must not lose
the late-hiker timer. The round trip runs offline; the database tests need DATABASE_URL:

    DATABASE_URL=postgresql://trailmate:trailmate-local@localhost:5433/trailmate \
        python -m pytest tests/vidhatri/test_checkin_store.py -m live
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from orch_helpers import REF, start_on_time, to_plan_ready
from test_checkpoint_and_real_agents import at

from agents.checkin import CheckInMonitor, MemoryStore
from agents.checkin.monitor import CheckInRecord, Contact, HikeDetails
from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.adapters import CheckInAdapter, ReviewerAdapter
from orchestrator.postgres import (
    PostgresCheckInStore,
    checkin_from_json,
    checkin_to_json,
    connect,
)

S = TripStatus
PT = ZoneInfo("America/Los_Angeles")
URL = os.environ.get("DATABASE_URL")
live = pytest.mark.live


def record(**over) -> CheckInRecord:
    base: dict = {
        "trip_id": "t-1",
        "hike_ref": "t-1|2026-12-04|yose-mirror-lake",
        "hiker_ref": "u-1",
        "expected_return_at": datetime(2026, 12, 4, 15, 0, tzinfo=PT),
        "grace_minutes": 60,
        "status": "pending",
        "contacts": (Contact("u-1-ec1", "Mom"), Contact("u-1-ec2", "Sam")),
        "details": HikeDetails(
            "Alex",
            "Mirror Lake Trail",
            "Yosemite",
            "Happy Isles trailhead",
            datetime(2026, 12, 4, 12, 0, tzinfo=PT),
        ),
    }
    base.update(over)
    return CheckInRecord(**base)


# ---- offline: nothing is lost on the way to the database and back --------------------------
def test_a_record_survives_the_round_trip_with_every_field():
    full = record(
        status="overdue",
        reminded=True,
        checked_in_at=datetime(2026, 12, 4, 15, 30, tzinfo=PT),
        sunset=datetime(2026, 12, 4, 16, 55, tzinfo=PT),
        off_route_since=datetime(2026, 12, 4, 13, 5, tzinfo=PT),
        off_route_until=datetime(2026, 12, 4, 13, 20, tzinfo=PT),
    )
    back = checkin_from_json(checkin_to_json(full))
    assert back == full
    assert back.contacts == full.contacts and isinstance(back.contacts, tuple)
    assert back.alert_at == full.alert_at  # the timer logic sees the same record


def test_missing_optional_times_stay_none():
    back = checkin_from_json(checkin_to_json(record()))
    assert back.checked_in_at is None and back.sunset is None
    assert back.off_route_since is None and back.off_route_until is None


def test_the_stored_text_has_no_phone_number():
    text = checkin_to_json(record())
    assert "+1" not in text and "phone" not in text.lower()
    assert "Mom" in text  # a contact's first name and ID only


# ---- database ------------------------------------------------------------------------------
@pytest.fixture
def conn():
    if not URL:
        pytest.skip("DATABASE_URL is not set")
    connection = connect(URL)
    connection.execute("DROP TABLE IF EXISTS orch_checkins")
    yield connection
    connection.close()


@live
def test_put_get_active_and_delete_behave_like_the_memory_store(conn):
    for store in (PostgresCheckInStore(conn), MemoryStore()):
        a = record()
        b = record(
            trip_id="t-2", hike_ref="t-2|2026-12-04|yose-mirror-lake", hiker_ref="u-2"
        )
        done = record(
            trip_id="t-3",
            hike_ref="t-3|2026-12-04|yose-mirror-lake",
            status="checked_in",
        )
        for r in (a, b, done):
            store.put(r)
        assert store.get(a.hike_ref) == a and store.get("nope") is None
        assert {r.hike_ref for r in store.active()} == {a.hike_ref, b.hike_ref}
        store.put(record(status="escalated"))  # put replaces
        assert store.get(a.hike_ref).status == "escalated"
        assert store.delete_trip("t-1") == 1 and store.get(a.hike_ref) is None
        assert store.delete_trip("t-1") == 0
        assert {r.hike_ref for r in store.active()} == {b.hike_ref}


def _orch(conn, notifier):
    monitor = CheckInMonitor(notifier, PostgresCheckInStore(conn))
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), checkin=CheckInAdapter(monitor)
    )
    return Orchestrator(agents, clock=lambda: fakes.NOW), monitor


class Sink:
    def __init__(self) -> None:
        self.messages: list = []

    def send(self, message) -> None:
        self.messages.append(message)


@live
def test_a_restart_in_the_middle_of_a_hike_does_not_lose_the_timer(conn):
    first = Sink()
    orch, _ = _orch(conn, first)
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at

    # The server restarts: a new Monitor over the same database, nothing in memory.
    second = Sink()
    orch2, monitor2 = _orch(conn, second)
    orch2.trips = (
        orch.trips
    )  # the trip itself is kept by its own store (tested elsewhere)
    at(orch2, expected + timedelta(hours=3))
    orch2.tick_checkins()
    late = [m for m in second.messages if m.kind == "late_hiker"]
    assert [m.recipient_ref for m in late] == ["contact-1"]  # Mom is alerted
    assert monitor2.store.get(f"t-1|{REF}").status == "escalated"

    # Another restart after the alert: nobody is alerted twice.
    third = Sink()
    orch3, _ = _orch(conn, third)
    orch3.trips = orch.trips
    at(orch3, expected + timedelta(hours=4))
    orch3.tick_checkins()
    assert [m for m in third.messages if m.kind == "late_hiker"] == []


@live
def test_with_the_memory_store_the_same_restart_loses_the_timer():
    """The control: this is the bug the Postgres store fixes."""
    sink = Sink()
    monitor = CheckInMonitor(sink, MemoryStore())
    agents = make_stub_agents(
        reviewer=ReviewerAdapter(), checkin=CheckInAdapter(monitor)
    )
    orch = Orchestrator(agents, clock=lambda: fakes.NOW)
    to_plan_ready(orch)
    start_on_time(orch)
    expected = orch.get("t-1").check_ins[REF].expected_return_at
    restarted = CheckInMonitor(Sink(), MemoryStore())
    assert list(restarted.store.active()) == []
    at(orch, expected + timedelta(hours=3))
    assert (
        restarted.tick(orch.clock()) == []
    )  # nothing to alert: the hiker is forgotten


@live
def test_ending_the_trip_deletes_the_check_in(conn):
    orch, monitor = _orch(conn, Sink())
    to_plan_ready(orch)
    start_on_time(orch)
    assert monitor.store.get(f"t-1|{REF}") is not None
    assert orch.check_in("t-1", REF).status == S.COMPLETED
    assert monitor.store.get(f"t-1|{REF}") is None  # privacy: gone with the trip
