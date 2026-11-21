"""The sent-alert log: why an alert is never sent twice, and what the alert history shows."""

from __future__ import annotations

import os
import uuid
from datetime import datetime, timezone

import pytest

from notifier.sent_log import InMemorySentLog, PostgresSentLog, SqliteSentLog

T = datetime(2026, 11, 20, 18, 0, tzinfo=timezone.utc)  # noqa: UP017


@pytest.fixture(
    params=["memory", "sqlite", pytest.param("postgres", marks=pytest.mark.live)]
)
def log(request, tmp_path):
    if request.param == "memory":
        yield InMemorySentLog()
    elif request.param == "sqlite":
        yield SqliteSentLog(tmp_path / "s.db")
    else:  # needs a database: run with DATABASE_URL set and `-m live`
        url = os.environ.get("DATABASE_URL")
        if not url:
            pytest.skip("DATABASE_URL is not set")
        import psycopg

        conn = psycopg.connect(url, autocommit=True)
        table = f"notifier_attempts_test_{uuid.uuid4().hex[:8]}"  # never the real table
        try:
            yield PostgresSentLog(conn, table=table)
        finally:
            conn.execute(f"DROP TABLE IF EXISTS {table}")
            conn.close()


def test_a_key_is_not_sent_until_a_send_succeeded(log) -> None:
    assert not log.was_sent("k", "sms")
    log.record(
        "k",
        "sms",
        "failed",
        T,
        error="boom",
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert not log.was_sent("k", "sms") and not log.any_sent("k")
    log.record(
        "k",
        "email",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert (
        log.was_sent("k", "email")
        and log.any_sent("k")
        and not log.was_sent("k", "sms")
    )


def test_history_is_newest_first_and_has_no_body_or_phone_number(log) -> None:
    log.record(
        "k1",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    later = T.replace(hour=19)
    log.record(
        "k2",
        "sms",
        "failed",
        later,
        error="21608",
        recipient_ref="c1",
        kind="late_hiker",
        alert_id="a2",
    )
    log.record(
        "k3",
        "sms",
        "sent",
        later,
        recipient_ref="someone-else",
        kind="late_hiker",
        alert_id="a3",
    )
    rows = log.history("c1")
    assert [r.alert_id for r in rows] == ["a2", "a1"]
    assert [r.status for r in rows] == ["failed", "sent"]
    assert set(vars(rows[0])) >= {"alert_id", "kind", "channel", "created_at", "status"}
    assert not any("+1" in str(v) for v in vars(rows[0]).values())


def test_the_stored_alert_comes_back_for_a_repeat(log) -> None:
    log.record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
        alert_json='{"x": 1}',
    )
    assert log.alert_json("k") == '{"x": 1}'
    assert log.alert_json("nope") is None


def test_forget_deletes_everything_about_a_person(log) -> None:
    log.record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert log.forget("c1") == 1
    assert log.history("c1") == [] and not log.any_sent("k")


def test_the_sqlite_log_survives_a_restart(tmp_path) -> None:
    path = tmp_path / "s.db"
    SqliteSentLog(path).record(
        "k",
        "sms",
        "sent",
        T,
        recipient_ref="c1",
        kind="campsite_opening",
        alert_id="a1",
    )
    assert SqliteSentLog(path).was_sent("k", "sms")


class RecordingConn:
    """Stands in for a Postgres connection: keeps every statement, answers nothing."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple]] = []

    def execute(self, sql: str, args: tuple = ()):
        self.calls.append((sql, args))
        return self

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    rowcount = 0


def test_the_postgres_log_refuses_an_unsafe_table_name() -> None:
    with pytest.raises(ValueError):
        PostgresSentLog(RecordingConn(), table="x; DROP TABLE users")


def test_every_postgres_statement_has_as_many_placeholders_as_values() -> None:
    """Offline check of the SQL text; the real run is the `live` variant of the tests above."""
    conn = RecordingConn()
    log = PostgresSentLog(conn)
    log.record("k", "sms", "sent", T, recipient_ref="c1", kind="x", alert_id="a")
    log.was_sent("k", "sms")
    log.any_sent("k")
    log.alert_json("k")
    log.history("c1")
    log.forget("c1")
    for sql, args in conn.calls:
        assert sql.count("%s") == len(args), sql
