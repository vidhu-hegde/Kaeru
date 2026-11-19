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

import json
from collections.abc import Iterable, Sequence
from dataclasses import asdict
from datetime import datetime
from typing import Any

from agents.checkin.monitor import CheckInRecord, HikeDetails
from agents.checkin.monitor import Contact as CheckInContact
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


# ---- the Check-in Monitor's store -----------------------------------------------------------
CHECKIN_SCHEMA = """
CREATE TABLE IF NOT EXISTS orch_checkins (
    hike_ref text PRIMARY KEY,
    trip_id  text NOT NULL,
    status   text NOT NULL,
    data     jsonb NOT NULL
);
CREATE INDEX IF NOT EXISTS orch_checkins_trip ON orch_checkins (trip_id);
"""


def checkin_to_json(record: CheckInRecord) -> str:
    return json.dumps(
        asdict(record),
        default=lambda o: o.isoformat() if isinstance(o, datetime) else str(o),
    )


def checkin_from_json(text: str) -> CheckInRecord:
    def when(value: str | None) -> datetime | None:
        return datetime.fromisoformat(value) if value else None

    d = json.loads(text)
    details = d.pop("details")
    details["start_time"] = when(details["start_time"])
    contacts = tuple(CheckInContact(**c) for c in d.pop("contacts"))
    for name in (
        "expected_return_at",
        "checked_in_at",
        "sunset",
        "off_route_since",
        "off_route_until",
    ):
        d[name] = when(d.get(name))
    return CheckInRecord(contacts=contacts, details=HikeDetails(**details), **d)


class PostgresCheckInStore:
    """The Check-in Monitor's `Store` (agents/checkin/monitor.py) on Postgres, so a server restart
    in the middle of a hike does not lose the late-hiker timer. Same behaviour as `MemoryStore`.

    A record holds the hiker's first name, the trail and times, and the contacts' IDs (never a
    phone number). `delete_trip` removes it when the trip ends (CLAUDE.md: delete after the trip).
    """

    def __init__(self, conn: Any) -> None:
        self.conn = conn
        conn.execute(CHECKIN_SCHEMA)

    def get(self, hike_ref: str) -> CheckInRecord | None:
        row = self.conn.execute(
            "SELECT data FROM orch_checkins WHERE hike_ref = %s", (hike_ref,)
        ).fetchone()
        return checkin_from_json(_text(row[0])) if row else None

    def put(self, record: CheckInRecord) -> None:
        self.conn.execute(
            """
            INSERT INTO orch_checkins (hike_ref, trip_id, status, data)
            VALUES (%s, %s, %s, %s::jsonb)
            ON CONFLICT (hike_ref) DO UPDATE SET
                trip_id = EXCLUDED.trip_id, status = EXCLUDED.status, data = EXCLUDED.data
            """,
            (record.hike_ref, record.trip_id, record.status, checkin_to_json(record)),
        )

    def active(self) -> Iterable[CheckInRecord]:
        rows = self.conn.execute(
            "SELECT data FROM orch_checkins WHERE status <> 'checked_in' ORDER BY hike_ref"
        ).fetchall()
        return [checkin_from_json(_text(r[0])) for r in rows]

    def delete_trip(self, trip_id: str) -> int:
        return self.conn.execute(
            "DELETE FROM orch_checkins WHERE trip_id = %s", (trip_id,)
        ).rowcount
