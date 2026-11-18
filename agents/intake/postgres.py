"""Postgres store for Intake conversations, so a restart picks up mid-questions.

Each trip's conversation (the answers so far, which question was reopened, whether the user
confirmed) is one row of plain JSON in `orch_intake_sessions`. It follows the Orchestrator's
Postgres stores (`orchestrator/postgres.py`, #41): one connection in autocommit mode, used by
one thread at a time, and the table is created on first use, so `db/init/` isn't edited.

The answers include names, phone numbers and emails until the user finishes and they move to
the user store. `delete` (via `IntakeAgent.forget`) removes the row. The Orchestrator calls it
when an account is deleted or a trip is over. Keep the database private (CLAUDE.md).

Needs a running database, so the real-database test is marked `live`.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS orch_intake_sessions (
    trip_id     text PRIMARY KEY,
    user_id     text NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    data        jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS orch_intake_sessions_user ON orch_intake_sessions (user_id);
"""


def connect(database_url: str) -> Any:
    """A connection in autocommit mode. The caller closes it on shutdown."""
    import psycopg

    return psycopg.connect(database_url, autocommit=True)


class PostgresSessionStore:
    """`SessionStore` on Postgres. Same behaviour as `InMemoryStore`."""

    def __init__(self, conn: Any) -> None:
        self.conn = conn
        self.conn.execute(SCHEMA)

    def get(self, trip_id: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            "SELECT data FROM orch_intake_sessions WHERE trip_id = %s", (trip_id,)
        ).fetchone()
        return _as_dict(row[0]) if row else None

    def put(self, trip_id: str, state: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT INTO orch_intake_sessions (trip_id, user_id, updated_at, data)
            VALUES (%s, %s, now(), %s::jsonb)
            ON CONFLICT (trip_id) DO UPDATE SET
                user_id = EXCLUDED.user_id, updated_at = now(), data = EXCLUDED.data
            """,
            (trip_id, state["user_id"], json.dumps(state)),
        )

    def delete(self, trip_id: str) -> bool:
        cur = self.conn.execute(
            "DELETE FROM orch_intake_sessions WHERE trip_id = %s", (trip_id,)
        )
        return cur.rowcount > 0

    def delete_unfinished_before(self, cutoff: datetime) -> int:
        """Delete conversations never confirmed by the user and not saved since `cutoff`."""
        cur = self.conn.execute(
            """
            DELETE FROM orch_intake_sessions
            WHERE updated_at < %s
              AND NOT COALESCE((data->>'confirmed')::boolean, false)
            """,
            (cutoff,),
        )
        return cur.rowcount


def _as_dict(value: Any) -> dict[str, Any]:
    """psycopg returns jsonb already parsed; text is parsed here, just in case."""
    return json.loads(value) if isinstance(value, str) else dict(value)
