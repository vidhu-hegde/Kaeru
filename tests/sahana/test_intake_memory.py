"""Intake memory: conversations survive a restart, and `forget` deletes them.

The same checks run on both stores: `InMemoryStore`, and `PostgresSessionStore` through a small
stand-in connection (offline). One test marked `live` runs on a real Postgres.
"""

from __future__ import annotations

import os
import re
import uuid
from typing import Any

import pytest

# Same folder: pytest puts it on the import path.
from test_intake_agent import NOW, WATCH_TRIP

from agents.intake import InMemoryStore, IntakeAgent
from agents.intake.postgres import PostgresSessionStore


class FakeCursor:
    def __init__(self, rows: list[tuple[Any, ...]] | None = None, rowcount: int = 0):
        self.rows = rows or []
        self.rowcount = rowcount

    def fetchone(self) -> tuple[Any, ...] | None:
        return self.rows[0] if self.rows else None


class FakeConnection:
    """Understands the 4 statements PostgresSessionStore sends, and keeps rows in a dict
    the way Postgres would (jsonb comes back already parsed)."""

    def __init__(self) -> None:
        import json

        self._json = json
        self.rows: dict[str, dict[str, Any]] = {}
        self.statements: list[str] = []

    def execute(self, sql: str, params: tuple[Any, ...] = ()) -> FakeCursor:
        text = re.sub(r"\s+", " ", sql).strip()
        self.statements.append(text.split(" ")[0])
        if text.startswith("CREATE TABLE"):
            return FakeCursor()
        if text.startswith("SELECT data FROM orch_intake_sessions WHERE trip_id"):
            row = self.rows.get(params[0])
            return FakeCursor([(row["data"],)] if row else [])
        if text.startswith("INSERT INTO orch_intake_sessions"):
            trip_id, user_id, data = params
            self.rows[trip_id] = {"user_id": user_id, "data": self._json.loads(data)}
            return FakeCursor(rowcount=1)
        if text.startswith("DELETE FROM orch_intake_sessions WHERE trip_id"):
            found = self.rows.pop(params[0], None) is not None
            return FakeCursor(rowcount=int(found))
        raise AssertionError(f"unexpected SQL: {text[:60]}")


@pytest.fixture(params=["memory", "postgres-offline"])
def store(request):
    if request.param == "memory":
        return InMemoryStore()
    return PostgresSessionStore(FakeConnection())


def agent(store) -> IntakeAgent:
    return IntakeAgent(store=store, clock=lambda: NOW)


def answer_first(a: IntakeAgent, trip: str, n: int):
    r = a.handle(trip, "hello")
    for _, value in WATCH_TRIP[:n]:
        r = a.handle(trip, value)
    return r


# ---- a restart picks up mid-questions -----------------------------------------------------
def test_a_restart_resumes_at_the_next_unanswered_question(store):
    answer_first(agent(store), "t-1", 6)  # name ... leave
    restarted = agent(store)  # a new process: only the store is shared
    r = restarted.handle("t-1", "2")  # answers "fewest nights", the next question
    assert r.question.id == "people"


def test_a_restart_keeps_a_finished_trip_finished(store):
    first = agent(store)
    first.handle("t-1", "hello")
    for _, value in WATCH_TRIP:
        first.handle("t-1", value)
    assert first.handle("t-1", "save").complete
    r = agent(store).change("t-1", "people")  # e.g. edits it a day later
    assert r.question.id == "people"
    assert store.get("t-1")["answers"]["name"] == "Maya"


def test_the_saved_state_is_plain_json(store):
    answer_first(agent(store), "t-1", 4)
    import json

    saved = store.get("t-1")
    assert json.loads(json.dumps(saved)) == saved
    assert saved["user_id"] == "u-t-1" and saved["answers"]["campgrounds"] == [232447]


# ---- forget --------------------------------------------------------------------------------
def test_forget_deletes_every_answer_including_phone_numbers(store):
    a = agent(store)
    answer_first(
        a, "t-1", len(WATCH_TRIP)
    )  # includes the user's and the contact's numbers
    assert "+14155550199" in str(store.get("t-1"))
    assert a.forget("t-1") is True
    assert store.get("t-1") is None


def test_forget_twice_is_safe(store):
    a = agent(store)
    answer_first(a, "t-1", 2)
    assert a.forget("t-1") is True
    assert a.forget("t-1") is False
    assert a.forget("never-existed") is False


def test_forget_only_touches_that_trip(store):
    a = agent(store)
    answer_first(a, "t-1", 2)
    answer_first(a, "t-2", 3)
    a.forget("t-1")
    assert store.get("t-1") is None
    assert store.get("t-2")["answers"]["name"] == "Maya"


def test_after_forget_intake_starts_again_from_the_first_question(store):
    a = agent(store)
    answer_first(a, "t-1", 5)
    a.forget("t-1")
    r = a.handle("t-1", "hello")
    assert r.question.id == "name"
    assert r.profile is None and r.watch is None and r.contacts == ()


def test_the_postgres_store_creates_its_table_first():
    conn = FakeConnection()
    PostgresSessionStore(conn)
    assert conn.statements == ["CREATE"]


# ---- live: a real Postgres (Docker Compose database) ---------------------------------------
@pytest.mark.live
def test_on_a_real_postgres():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("set DATABASE_URL (see .env.example) to run against Postgres")
    pytest.importorskip("psycopg")
    from agents.intake.postgres import connect

    conn = connect(url)
    trip = f"test-{uuid.uuid4().hex[:8]}"
    try:
        db = PostgresSessionStore(conn)
        answer_first(agent(db), trip, 6)
        r = agent(PostgresSessionStore(conn)).handle(trip, "2")  # restart
        assert r.question.id == "people"
        assert agent(db).forget(trip) is True
        assert db.get(trip) is None
    finally:
        conn.execute("DELETE FROM orch_intake_sessions WHERE trip_id = %s", (trip,))
        conn.close()
