"""The sent-alert log. It is why an alert is never sent twice, and it feeds the alert history.

One row per attempt: (idempotency key, channel, sent/failed). It stores no phone numbers, no
email addresses and no message text (except the Alert JSON of a campsite alert, so a repeat can
return the same Alert). `forget` deletes everything about a person (CLAUDE.md: delete after the trip).
"""

from __future__ import annotations

import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True)
class HistoryRow:
    alert_id: str
    kind: str
    channel: str
    created_at: datetime
    status: str  # "sent" | "failed"


class SentLog(Protocol):
    def record(
        self,
        key: str,
        channel: str,
        status: str,
        created_at: datetime,
        *,
        recipient_ref: str,
        kind: str,
        alert_id: str,
        error: str | None = None,
        alert_json: str | None = None,
    ) -> None: ...
    def was_sent(self, key: str, channel: str) -> bool: ...
    def any_sent(self, key: str) -> bool: ...
    def alert_json(self, key: str) -> str | None: ...
    def history(self, recipient_ref: str) -> list[HistoryRow]: ...
    def forget(self, recipient_ref: str) -> int: ...


@dataclass(frozen=True)
class _Row:
    key: str
    channel: str
    status: str
    created_at: datetime
    recipient_ref: str
    kind: str
    alert_id: str
    error: str | None
    alert_json: str | None


class InMemorySentLog:
    def __init__(self) -> None:
        self._rows: list[_Row] = []
        self._lock = threading.Lock()

    def record(
        self, key, channel, status, created_at, *, recipient_ref, kind, alert_id,
        error=None, alert_json=None,
    ) -> None:  # fmt: skip
        with self._lock:
            self._rows.append(
                _Row(
                    key,
                    channel,
                    status,
                    created_at,
                    recipient_ref,
                    kind,
                    alert_id,
                    error,
                    alert_json,
                )
            )

    def was_sent(self, key: str, channel: str) -> bool:
        return any(
            r.key == key and r.channel == channel and r.status == "sent"
            for r in self._rows
        )

    def any_sent(self, key: str) -> bool:
        return any(r.key == key and r.status == "sent" for r in self._rows)

    def alert_json(self, key: str) -> str | None:
        for r in self._rows:
            if r.key == key and r.status == "sent" and r.alert_json:
                return r.alert_json
        return None

    def history(self, recipient_ref: str) -> list[HistoryRow]:
        mine = [
            (i, r) for i, r in enumerate(self._rows) if r.recipient_ref == recipient_ref
        ]
        mine.sort(key=lambda p: (p[1].created_at, p[0]), reverse=True)
        return [
            HistoryRow(r.alert_id, r.kind, r.channel, r.created_at, r.status)
            for _, r in mine
        ]

    def forget(self, recipient_ref: str) -> int:
        with self._lock:
            before = len(self._rows)
            self._rows = [r for r in self._rows if r.recipient_ref != recipient_ref]
            return before - len(self._rows)


class SqliteSentLog:
    """The same log in a file, so a restart never forgets what was sent."""

    def __init__(self, path: str | Path) -> None:
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS attempts (id INTEGER PRIMARY KEY AUTOINCREMENT,"
            " key TEXT NOT NULL, channel TEXT NOT NULL, status TEXT NOT NULL,"
            " created_at TEXT NOT NULL, recipient_ref TEXT NOT NULL, kind TEXT NOT NULL,"
            " alert_id TEXT NOT NULL, error TEXT, alert_json TEXT)"
        )
        self._db.execute("CREATE INDEX IF NOT EXISTS by_key ON attempts (key)")
        self._db.execute(
            "CREATE INDEX IF NOT EXISTS by_person ON attempts (recipient_ref)"
        )
        self._db.commit()

    def record(
        self, key, channel, status, created_at, *, recipient_ref, kind, alert_id,
        error=None, alert_json=None,
    ) -> None:  # fmt: skip
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO attempts (key, channel, status, created_at, recipient_ref, kind,"
                " alert_id, error, alert_json) VALUES (?,?,?,?,?,?,?,?,?)",
                (key, channel, status, created_at.astimezone(UTC).isoformat(), recipient_ref,
                 kind, alert_id, error, alert_json),
            )  # fmt: skip

    def _one(self, sql: str, args: tuple) -> tuple | None:
        with self._lock:
            return self._db.execute(sql, args).fetchone()

    def was_sent(self, key: str, channel: str) -> bool:
        return (
            self._one(
                "SELECT 1 FROM attempts WHERE key=? AND channel=? AND status='sent'",
                (key, channel),
            )
            is not None
        )

    def any_sent(self, key: str) -> bool:
        return (
            self._one("SELECT 1 FROM attempts WHERE key=? AND status='sent'", (key,))
            is not None
        )

    def alert_json(self, key: str) -> str | None:
        row = self._one(
            "SELECT alert_json FROM attempts WHERE key=? AND status='sent' AND alert_json IS NOT NULL",
            (key,),
        )
        return row[0] if row else None

    def history(self, recipient_ref: str) -> list[HistoryRow]:
        with self._lock:
            rows = self._db.execute(
                "SELECT alert_id, kind, channel, created_at, status FROM attempts"
                " WHERE recipient_ref=? ORDER BY created_at DESC, id DESC",
                (recipient_ref,),
            ).fetchall()
        return [
            HistoryRow(a, k, c, datetime.fromisoformat(t), s) for a, k, c, t, s in rows
        ]

    def forget(self, recipient_ref: str) -> int:
        with self._lock, self._db:
            return self._db.execute(
                "DELETE FROM attempts WHERE recipient_ref=?", (recipient_ref,)
            ).rowcount


class PostgresSentLog:
    """The same log in the app's Postgres, for hosts with no disk (the free Render plan forgets a
    SQLite file on every redeploy, so a restart could send the same alert twice).

    `conn` is an open psycopg connection in autocommit mode (what `orchestrator.postgres.connect`
    makes). The table is created on first use. `table` exists so the tests never touch the real one.
    Stores no phone numbers, addresses or message text, same as the other logs.
    """

    def __init__(self, conn: Any, table: str = "notifier_attempts") -> None:
        if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", table):
            raise ValueError(f"not a safe table name: {table!r}")
        self._conn, self._table = conn, table
        self._lock = threading.Lock()
        with self._lock:
            conn.execute(
                f"CREATE TABLE IF NOT EXISTS {table} (id bigserial PRIMARY KEY,"
                " key text NOT NULL, channel text NOT NULL, status text NOT NULL,"
                " created_at timestamptz NOT NULL, recipient_ref text NOT NULL,"
                " kind text NOT NULL, alert_id text NOT NULL, error text, alert_json text)"
            )
            conn.execute(f"CREATE INDEX IF NOT EXISTS {table}_key ON {table} (key)")
            conn.execute(
                f"CREATE INDEX IF NOT EXISTS {table}_person ON {table} (recipient_ref)"
            )

    def record(
        self, key, channel, status, created_at, *, recipient_ref, kind, alert_id,
        error=None, alert_json=None,
    ) -> None:  # fmt: skip
        with self._lock:
            self._conn.execute(
                f"INSERT INTO {self._table} (key, channel, status, created_at, recipient_ref,"
                " kind, alert_id, error, alert_json) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                (key, channel, status, created_at.astimezone(UTC), recipient_ref, kind,
                 alert_id, error, alert_json),
            )  # fmt: skip

    def _one(self, sql: str, args: tuple) -> tuple | None:
        with self._lock:
            return self._conn.execute(sql, args).fetchone()

    def was_sent(self, key: str, channel: str) -> bool:
        return (
            self._one(
                f"SELECT 1 FROM {self._table} WHERE key=%s AND channel=%s AND status='sent'",
                (key, channel),
            )
            is not None
        )

    def any_sent(self, key: str) -> bool:
        return (
            self._one(
                f"SELECT 1 FROM {self._table} WHERE key=%s AND status='sent'", (key,)
            )
            is not None
        )

    def alert_json(self, key: str) -> str | None:
        row = self._one(
            f"SELECT alert_json FROM {self._table}"
            " WHERE key=%s AND status='sent' AND alert_json IS NOT NULL",
            (key,),
        )
        return row[0] if row else None

    def history(self, recipient_ref: str) -> list[HistoryRow]:
        with self._lock:
            rows = self._conn.execute(
                f"SELECT alert_id, kind, channel, created_at, status FROM {self._table}"
                " WHERE recipient_ref=%s ORDER BY created_at DESC, id DESC",
                (recipient_ref,),
            ).fetchall()
        return [HistoryRow(a, k, c, t, s) for a, k, c, t, s in rows]

    def forget(self, recipient_ref: str) -> int:
        with self._lock:
            return self._conn.execute(
                f"DELETE FROM {self._table} WHERE recipient_ref=%s", (recipient_ref,)
            ).rowcount
