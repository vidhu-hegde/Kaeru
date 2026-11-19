"""Where the app keeps what must survive a restart: the user's profile and contacts, and the trips.

Two small ports, each with an in-memory version for tests and the demo and a Postgres version
(`orchestrator/postgres.py`) for the real app.

- `UserStore`: the profile and ALL contacts, with phone numbers and emails. Only the Notifier
  and the Check-in Monitor look a contact up, by `contact_id`, at send time. A trip record, a plan
  or a view never carries a phone number or an email.
- `TripStore`: every `TripRecord`, saved after each change and loaded when the app starts.

Both can delete everything for one user (`DELETE /me`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Protocol

from pydantic import TypeAdapter

from schemas import Contact, UserProfile

from .state import TripRecord

TRIP = TypeAdapter(TripRecord)


def trip_to_json(trip: TripRecord) -> str:
    return TRIP.dump_json(trip).decode()


def trip_from_json(text: str | bytes) -> TripRecord:
    return TRIP.validate_json(text)


class UserStore(Protocol):
    def save(
        self,
        user_id: str,
        profile: UserProfile | None,
        contacts: Sequence[Contact],
    ) -> None: ...

    def profile(self, user_id: str) -> UserProfile | None: ...

    def contacts(self, user_id: str) -> tuple[Contact, ...]: ...

    def contact(self, contact_id: str) -> Contact | None:
        """One contact by its ID, whoever it belongs to (the Notifier looks people up this way)."""
        ...

    def delete(self, user_id: str) -> None: ...


class TripStore(Protocol):
    def save(self, trip: TripRecord) -> None: ...

    def delete(self, trip_id: str) -> None: ...

    def load_all(self) -> Iterable[TripRecord]: ...


class InMemoryUserStore:
    def __init__(self) -> None:
        self._profiles: dict[str, UserProfile] = {}
        self._contacts: dict[str, tuple[Contact, ...]] = {}

    def save(
        self,
        user_id: str,
        profile: UserProfile | None,
        contacts: Sequence[Contact],
    ) -> None:
        if profile is not None:
            self._profiles[user_id] = profile
        self._contacts[user_id] = tuple(contacts)

    def profile(self, user_id: str) -> UserProfile | None:
        return self._profiles.get(user_id)

    def contacts(self, user_id: str) -> tuple[Contact, ...]:
        return self._contacts.get(user_id, ())

    def contact(self, contact_id: str) -> Contact | None:
        for contacts in self._contacts.values():
            for c in contacts:
                if c.contact_id == contact_id:
                    return c
        return None

    def delete(self, user_id: str) -> None:
        self._profiles.pop(user_id, None)
        self._contacts.pop(user_id, None)


class InMemoryTripStore:
    """Keeps trips as JSON text, so a test through this store proves a trip survives a restart."""

    def __init__(self) -> None:
        self._rows: dict[str, str] = {}

    def save(self, trip: TripRecord) -> None:
        self._rows[trip.trip_id] = trip_to_json(trip)

    def delete(self, trip_id: str) -> None:
        self._rows.pop(trip_id, None)

    def load_all(self) -> list[TripRecord]:
        return [trip_from_json(text) for text in self._rows.values()]
