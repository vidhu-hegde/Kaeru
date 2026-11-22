"""Accounts, sessions and the whole app on a real database. Run with DATABASE_URL set:

    DATABASE_URL=postgresql://trailmate:trailmate-local@localhost:5433/trailmate \
        python -m pytest tests/vidhatri/test_postgres_app.py -m live
"""

from __future__ import annotations

import os
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.api import CSRF_HEADER
from app.auth import Account, Auth, PostgresAuthStore, Session
from app.wiring import build_runtime, create_app_from_env
from orchestrator import fakes
from orchestrator.postgres import connect

pytestmark = pytest.mark.live
URL = os.environ.get("DATABASE_URL")
TABLES = (
    "app_sessions",
    "app_accounts",
    "orch_trips",
    "orch_user_profiles",
    "orch_user_contacts",
)


@pytest.fixture
def conn():
    if not URL:
        pytest.skip("DATABASE_URL is not set")
    connection = connect(URL)
    for table in TABLES:
        connection.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    yield connection
    connection.close()


def test_the_auth_store_keeps_accounts_and_sessions(conn):
    store = PostgresAuthStore(conn)
    account = Account("u-1", "a@example.com", "hash", "Alex", fakes.NOW)
    assert store.add_account(account) and not store.add_account(account)
    assert store.account_by_email("a@example.com").user_id == "u-1"
    live = Session("h1", "u-1", "csrf", fakes.NOW + timedelta(days=1))
    old = Session("h2", "u-1", "csrf", fakes.NOW - timedelta(days=1))
    store.add_session(live)
    store.add_session(old)
    assert store.session("h1") == live
    assert store.delete_expired(fakes.NOW) == 1 and store.session("h2") is None
    store.delete_account("u-1")  # the sessions go with the account
    assert store.session("h1") is None and store.account("u-1") is None


def test_accounts_and_trips_survive_a_restart(conn):
    env = {"DATABASE_URL": URL, "SCHEDULER": "off", "COOKIE_SECURE": "true"}
    first = TestClient(create_app_from_env(env), base_url="https://testserver")
    r = first.post(
        "/api/v1/auth/signup",
        json={"email": "a@example.com", "password": "correct horse battery"},
    )
    csrf = r.json()["csrf_token"]
    trip = first.post("/api/v1/trips", headers={CSRF_HEADER: csrf}).json()["trip_id"]

    second = TestClient(create_app_from_env(env), base_url="https://testserver")
    assert second.get("/api/v1/trips").status_code == 401  # a new browser has no cookie
    login = second.post(
        "/api/v1/auth/login",
        json={"email": "a@example.com", "password": "correct horse battery"},
    )
    assert login.status_code == 200
    assert [t["trip_id"] for t in second.get("/api/v1/trips").json()["trips"]] == [trip]
    assert build_runtime(env).status()["storage"] == "postgres"


def test_passwords_are_never_stored_in_the_clear(conn):
    auth = Auth(PostgresAuthStore(conn))
    auth.sign_up("a@example.com", "correct horse battery", "Alex")
    stored = conn.execute("SELECT password_hash FROM app_accounts").fetchone()[0]
    assert "correct horse battery" not in stored and stored.startswith("scrypt$")


def test_the_intake_conversation_lives_in_postgres_too(conn):
    """A restart must not lose what the user already told Intake (name, phone, trip dates)."""
    from agents.intake.postgres import PostgresSessionStore

    env = {"DATABASE_URL": URL, "SCHEDULER": "off"}
    runtime = build_runtime(env)
    assert isinstance(runtime.orch.agents.intake.store, PostgresSessionStore)
    trip_id = f"t-pg-{uuid4().hex[:8]}"  # the intake table is not dropped between runs
    runtime.orch.create_trip(trip_id)
    runtime.orch.handle_intake(trip_id, "Upper Pines in early December")
    restarted = build_runtime(env).orch.agents.intake.store
    assert restarted.get(trip_id) is not None


def test_the_late_hiker_timer_lives_in_postgres_too(conn):
    """A restart must not lose a running check-in timer."""
    from orchestrator.postgres import PostgresCheckInStore

    runtime = build_runtime({"DATABASE_URL": URL, "SCHEDULER": "off"})
    assert isinstance(runtime.orch.agents.checkin.monitor.store, PostgresCheckInStore)


def test_the_never_alert_twice_log_lives_in_postgres_too(conn):
    """A redeploy on a host with no disk must not forget which alerts were sent."""
    from notifier.sent_log import PostgresSentLog

    env = {
        "DATABASE_URL": URL,
        "SCHEDULER": "off",
        "SMTP_HOST": "smtp.example.com",
        "SMTP_USER": "u",
        "SMTP_PASSWORD": "p",
        "SMTP_FROM": "kaeru@example.com",
    }
    try:
        runtime = build_runtime(env)
        assert isinstance(runtime.orch.agents.notifier.log, PostgresSentLog)
        assert conn.execute("SELECT count(*) FROM notifier_attempts").fetchone() == (0,)
    finally:
        conn.execute("DROP TABLE IF EXISTS notifier_attempts")
