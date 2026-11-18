"""Intake memory: conversations survive a restart, and `forget` deletes them.

The same checks run on both stores: `InMemoryStore`, and `PostgresSessionStore` through a small
stand-in connection (offline). One test marked `live` runs on a real Postgres.
"""

from __future__ import annotations

import os
import re
import uuid
from datetime import timedelta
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

    def __init__(self, clock=None) -> None:
        import json

        self._json = json
        self._clock = clock or (lambda: NOW)  # stands in for Postgres's now()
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
            self.rows[trip_id] = {
                "user_id": user_id,
                "data": self._json.loads(data),
                "updated_at": self._clock(),
            }
            return FakeCursor(rowcount=1)
        if text.startswith(
            "DELETE FROM orch_intake_sessions WHERE updated_at < %s AND NOT COALESCE"
        ):
            (cutoff,) = params
            stale = [
                k
                for k, row in self.rows.items()
                if row["updated_at"] < cutoff and not row["data"].get("confirmed")
            ]
            for k in stale:
                del self.rows[k]
            return FakeCursor(rowcount=len(stale))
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


# ---- unfinished conversations are deleted after 30 days (Supriya, #46) ---------------------
class Clock:
    """A clock the test moves forward, shared by the agent and the store."""

    def __init__(self) -> None:
        self.now = NOW

    def __call__(self):
        return self.now

    def days_later(self, days: float) -> None:
        self.now += timedelta(days=days)


@pytest.fixture(params=["memory", "postgres-offline"])
def timed(request):
    clock = Clock()
    if request.param == "memory":
        store = InMemoryStore(clock=clock)
    else:
        store = PostgresSessionStore(FakeConnection(clock=clock))
    return IntakeAgent(store=store, clock=clock), store, clock


def test_an_abandoned_conversation_is_deleted_after_30_days(timed):
    a, store, clock = timed
    answer_first(a, "t-1", len(WATCH_TRIP))  # phone numbers given, never confirmed
    clock.days_later(31)
    assert a.forget_unfinished() == 1
    assert store.get("t-1") is None


def test_a_recent_one_is_kept(timed):
    a, store, clock = timed
    answer_first(a, "t-1", 5)
    clock.days_later(29)
    assert a.forget_unfinished() == 0
    assert store.get("t-1")["answers"]["name"] == "Maya"


def test_coming_back_restarts_the_30_days(timed):
    a, store, clock = timed
    answer_first(a, "t-1", 5)
    clock.days_later(25)
    a.handle("t-1", "4")  # answers the next question: saved again today
    clock.days_later(25)  # 50 days after starting, 25 after the last answer
    assert a.forget_unfinished() == 0
    assert store.get("t-1") is not None


def test_a_finished_conversation_is_kept_however_old(timed):
    """Finished ones belong to a real trip: `forget` removes them when the trip ends or the
    account is deleted, not this cleanup."""
    a, store, clock = timed
    a.handle("t-1", "hello")
    for _, value in WATCH_TRIP:
        a.handle("t-1", value)
    assert a.handle("t-1", "save").complete
    answer_first(a, "t-2", 3)  # another user, never finished
    clock.days_later(90)
    assert a.forget_unfinished() == 1
    assert store.get("t-1") is not None and store.get("t-2") is None


def test_after_the_cleanup_the_user_starts_again(timed):
    a, _, clock = timed
    answer_first(a, "t-1", 5)
    clock.days_later(31)
    a.forget_unfinished()
    r = a.handle("t-1", "hello")
    assert r.question.id == "name" and r.profile is None


def test_the_window_can_be_changed(timed):
    a, _, clock = timed
    answer_first(a, "t-1", 3)
    clock.days_later(8)
    assert a.forget_unfinished(older_than=timedelta(days=7)) == 1


@pytest.mark.live
def test_the_cleanup_on_a_real_postgres():
    url = os.environ.get("DATABASE_URL")
    if not url:
        pytest.skip("set DATABASE_URL (see .env.example) to run against Postgres")
    pytest.importorskip("psycopg")
    from agents.intake.postgres import connect

    conn = connect(url)
    old, new = (f"test-{uuid.uuid4().hex[:8]}" for _ in range(2))
    try:
        db = PostgresSessionStore(conn)
        answer_first(agent(db), old, 3)
        answer_first(agent(db), new, 3)
        conn.execute(  # pretend `old` was last touched 40 days ago
            "UPDATE orch_intake_sessions SET updated_at = now() - interval '40 days' "
            "WHERE trip_id = %s",
            (old,),
        )
        from datetime import UTC, datetime

        db.delete_unfinished_before(datetime.now(UTC) - timedelta(days=30))
        assert db.get(old) is None and db.get(new) is not None
    finally:
        for trip in (old, new):
            conn.execute("DELETE FROM orch_intake_sessions WHERE trip_id = %s", (trip,))
        conn.close()
