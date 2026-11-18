"""Orchestrator-local models: things that are NOT shared formats (yet).

Shared formats live in `schemas/` (Francesca). The user's profile, contacts and watch are the
shared `UserProfile`, `Contact` and `Watch`, and Intake's result is `agents.intake.models`. What is
left here is used only by the Orchestrator itself:
  - ContactRef: an emergency contact without a phone number or email
  - PendingConfirmation, Escalation

All are frozen and reject unknown fields, like the shared formats.
"""

from __future__ import annotations

from typing import Any

from pydantic import AwareDatetime, Field

from schemas.base import NonEmptyStr, Part

from .status import TripStatus

# Which park each campground is in (schemas/base.py CAMPGROUND_NAMES; trails.csv park_code).
PARK_OF: dict[int, str] = {
    232447: "yose",
    232449: "yose",
    232508: "acad",
    234674: "acad",
}


class ContactRef(Part):
    """An emergency contact as the Orchestrator keeps it: an ID and a name. The phone number and
    email stay in the user store and are looked up by the Notifier and the Check-in Monitor at send
    time, so a trip record, a plan or a view never carries them."""

    contact_id: NonEmptyStr
    name: NonEmptyStr


class PendingConfirmation(Part):
    """What the human-approval step shows the user: each field and where it came from."""

    trip_id: NonEmptyStr
    fields: dict[str, Any]
    source_text: dict[str, str] = Field(default_factory=dict)
    unconfirmed: tuple[str, ...]
    missing: tuple[
        str, ...
    ] = ()  # fields the Reader did not find: the user fills these in


class Escalation(Part):
    """The app stopped and needs the user (CLAUDE.md: 'Escalate to the user')."""

    reason: str  # an EscalationReason value
    message: NonEmptyStr  # plain words, shown to the user
    details: dict[str, str] = Field(default_factory=dict)
    resume_to: tuple[TripStatus, ...]  # where the trip may go after the user decides
    created_at: AwareDatetime
