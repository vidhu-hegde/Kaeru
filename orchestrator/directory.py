"""Where the Notifier finds a phone number or email: the Orchestrator's own user store.

The Notifier asks for a reference. Two kinds arrive:
- a contact ID: an emergency contact, or the user's own contact (`<user>-self`, which the watch
  uses for campsite alerts);
- the hiker's user ID: the Check-in Monitor's reminder goes to the hiker, by `hiker_ref`.
A user ID is answered with that user's own (`self`) contact.

Numbers and addresses are read here, at send time, and never leave this module except to the
Notifier (CLAUDE.md: store as little as possible; the web API never returns them).
"""

from __future__ import annotations

from schemas import Contact

from .stores import UserStore


class UserStoreDirectory:
    """Implements the Notifier's `ContactDirectory` on top of the `UserStore`."""

    def __init__(self, users: UserStore) -> None:
        self.users = users

    def lookup(self, contact_ref: str) -> Contact | None:
        found = self.users.contact(contact_ref)
        if found is not None:
            return found
        return next(
            (c for c in self.users.contacts(contact_ref) if c.role == "self"), None
        )
