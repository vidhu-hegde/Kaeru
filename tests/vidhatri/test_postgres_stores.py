"""The Postgres stores, against a real database. Run with DATABASE_URL set:

    DATABASE_URL=postgresql://trailmate:trailmate-local@localhost:5433/trailmate \
        python -m pytest tests/vidhatri/test_postgres_stores.py -m live
"""

from __future__ import annotations

import os

import pytest
from orch_helpers import start_on_time, to_plan_ready

from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.postgres import PostgresTripStore, PostgresUserStore, connect

pytestmark = pytest.mark.live
URL = os.environ.get("DATABASE_URL")


@pytest.fixture
def conn():
    if not URL:
        pytest.skip("DATABASE_URL is not set")
    connection = connect(URL)
    for table in ("orch_trips", "orch_user_profiles", "orch_user_contacts"):
        connection.execute(f"DROP TABLE IF EXISTS {table}")
    yield connection
    connection.close()


def _orch(conn):
    return Orchestrator(
        make_stub_agents(),
        clock=lambda: fakes.NOW,
        users=PostgresUserStore(conn),
        store=PostgresTripStore(conn),
    )


def test_a_trip_survives_a_restart_in_postgres(conn):
    orch = _orch(conn)
    to_plan_ready(orch)
    before = orch.get("t-1")
    restarted = _orch(conn)
    assert restarted.get("t-1") == before
    start_on_time(restarted)
    assert restarted.get("t-1").status == TripStatus.HIKE_ACTIVE


def test_contacts_keep_their_phone_numbers_and_deleting_the_user_removes_everything(
    conn,
):
    orch = _orch(conn)
    to_plan_ready(orch)
    users = PostgresUserStore(conn)
    assert any(c.phone for c in users.contacts("user-1"))
    assert users.profile("user-1").display_name == "Alex"
    assert orch.delete_user("user-1") == 1
    assert users.profile("user-1") is None
    assert users.contacts("user-1") == ()
    assert PostgresTripStore(conn).load_all() == []
    for table in ("orch_trips", "orch_user_profiles", "orch_user_contacts"):
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_replacing_contacts_removes_the_old_ones(conn):
    users = PostgresUserStore(conn)
    users.save("user-1", fakes.make_profile(), fakes.make_contacts(2))
    users.save("user-1", None, fakes.make_contacts(1))
    assert [c.contact_id for c in users.contacts("user-1")] == ["contact-1", "user-1"]


def test_a_contact_is_found_by_its_id_whoever_it_belongs_to(conn):
    users = PostgresUserStore(conn)
    users.save("user-1", fakes.make_profile(), fakes.make_contacts(2))
    assert users.contact("contact-2").name == "Sam"
    assert users.contact("user-1").role == "self"
    assert users.contact("nobody") is None
    users.delete("user-1")
    assert users.contact("contact-2") is None
