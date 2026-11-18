"""Where the Notifier finds a phone number or email: only here, only at send time."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Protocol

from schemas import Contact


class ContactDirectory(Protocol):
    def lookup(self, contact_ref: str) -> Contact | None: ...


class InMemoryDirectory:
    def __init__(self, contacts: Iterable[Contact] = ()) -> None:
        self._by_id = {c.contact_id: c for c in contacts}

    def lookup(self, contact_ref: str) -> Contact | None:
        return self._by_id.get(contact_ref)
