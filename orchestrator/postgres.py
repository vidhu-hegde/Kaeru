"""Postgres versions of the user store and the trip store (`orchestrator/stores.py`).

One connection, used by one thread at a time: the Orchestrator holds a lock around every call.
The tables are created on first use (`ensure_schema`), the same way the LangGraph checkpointer
creates its own, so nothing here edits `db/init/`.

Phone numbers and emails sit in `orch_user_contacts`, as JSON. They are the most sensitive thing
the app stores: keep the database private, and ask for column encryption before real users.
`delete` removes them. Run `DELETE /me` and the rows are gone.

Needs a running database, so it is only exercised by tests marked `live`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from schemas import Contact, UserProfile

from .state import TripRecord
from .stores import trip_from_json, trip_to_json

SCHEMA = """
CREATE TABLE IF NOT EXISTS orch_trips (
    trip_id     text PRIMARY KEY,
    user_id     text,
    status      text NOT NULL,
    updated_at  timestamptz,
    data        jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS orch_trips_user ON orch_trips (user_id);

CREATE TABLE IF NOT EXISTS orch_user_profiles (
    user_id text PRIMARY KEY,
    data    jsonb NOT NULL
);

CREATE TABLE IF NOT EXISTS orch_user_contacts (
    contact_id text PRIMARY KEY,
    user_id    text NOT NULL,
    data       jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS orch_user_contacts_user ON orch_user_contacts (user_id);
"""


def connect(database_url: str) -> Any:
    """A connection in autocommit mode. The caller closes it on shutdown."""
    import psycopg

    return psycopg.connect(database_url, autocommit=True)


def ensure_schema(conn: Any) -> None:
    conn.execute(SCHEMA)


class PostgresTripStore:
    def __init__(self, conn: Any) -> None:
        self.conn = conn
        ensure_schema(conn)

    def save(self, trip: TripRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO orch_trips (trip_id, user_id, status, updated_at, data)
            VALUES (%s, %s, %s, %s, %s::jsonb)
            ON CONFLICT (trip_id) DO UPDATE SET
                user_id = EXCLUDED.user_id, status = EXCLUDED.status,
                updated_at = EXCLUDED.updated_at, data = EXCLUDED.data
            """,
            (
                trip.trip_id,
                trip.user_id,
                trip.status.value,
                trip.updated_at,
                trip_to_json(trip),
            ),
        )

    def delete(self, trip_id: str) -> None:
        self.conn.execute("DELETE FROM orch_trips WHERE trip_id = %s", (trip_id,))

    def load_all(self) -> list[TripRecord]:
        rows = self.conn.execute("SELECT data FROM orch_trips").fetchall()
        return [trip_from_json(_text(row[0])) for row in rows]


class PostgresUserStore:
    def __init__(self, conn: Any) -> None:
        self.conn = conn
        ensure_schema(conn)

    def save(
        self,
        user_id: str,
        profile: UserProfile | None,
        contacts: Sequence[Contact],
    ) -> None:
        if profile is not None:
            self.conn.execute(
                """
                INSERT INTO orch_user_profiles (user_id, data) VALUES (%s, %s::jsonb)
                ON CONFLICT (user_id) DO UPDATE SET data = EXCLUDED.data
                """,
                (user_id, profile.model_dump_json()),
            )
        # The contacts list replaces the old one, so a removed contact is really gone.
        self.conn.execute(
            "DELETE FROM orch_user_contacts WHERE user_id = %s", (user_id,)
        )
        for contact in contacts:
            self.conn.execute(
                "INSERT INTO orch_user_contacts (contact_id, user_id, data) "
                "VALUES (%s, %s, %s::jsonb)",
                (contact.contact_id, user_id, contact.model_dump_json()),
            )

    def profile(self, user_id: str) -> UserProfile | None:
        row = self.conn.execute(
            "SELECT data FROM orch_user_profiles WHERE user_id = %s", (user_id,)
        ).fetchone()
        return UserProfile.model_validate_json(_text(row[0])) if row else None

    def contacts(self, user_id: str) -> tuple[Contact, ...]:
        rows = self.conn.execute(
            "SELECT data FROM orch_user_contacts WHERE user_id = %s ORDER BY contact_id",
            (user_id,),
        ).fetchall()
        return tuple(Contact.model_validate_json(_text(r[0])) for r in rows)

    def contact(self, contact_id: str) -> Contact | None:
        row = self.conn.execute(
            "SELECT data FROM orch_user_contacts WHERE contact_id = %s", (contact_id,)
        ).fetchone()
        return Contact.model_validate_json(_text(row[0])) if row else None

    def delete(self, user_id: str) -> None:
        self.conn.execute(
            "DELETE FROM orch_user_contacts WHERE user_id = %s", (user_id,)
        )
        self.conn.execute(
            "DELETE FROM orch_user_profiles WHERE user_id = %s", (user_id,)
        )


def _text(value: Any) -> str:
    """psycopg gives jsonb back as parsed Python; pydantic wants the JSON text."""
    import json

    return value if isinstance(value, str) else json.dumps(value)
