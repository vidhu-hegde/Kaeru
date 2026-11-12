"""What Intake produces: a user profile, contacts and (if there's no booking yet) a Watch.

The profile, contacts and Watch are the **shared formats** from `schemas/` (#4, schema 2.0.0),
so the Orchestrator, Planner, Safety, Notifier and Check-in Monitor get them exactly as defined
there, with no copying or translating. Only the question shown on screen and the result of one
message are Intake's own.
"""

from __future__ import annotations

from typing import Literal

from schemas import Contact, UserProfile, Watch
from schemas.base import Part, Provenance
from schemas.watch import QuietHours, WatchFilters

__all__ = [
    "Choice",
    "Contact",
    "IntakeResult",
    "Provenance",
    "Question",
    "QuietHours",
    "UserProfile",
    "Watch",
    "WatchFilters",
]


class Choice(Part):
    value: str
    label: str


class Question(Part):
    """One question, ready for the app to show. One question per screen."""

    id: str
    text: str
    kind: Literal["choice", "multi", "text", "phone", "email", "date", "review"]
    choices: tuple[Choice, ...] = ()
    checkbox: str | None = None  # Q9's "I need a wheelchair-accessible site."
    note: str | None = None  # a short line shown under the question


class IntakeResult(Part):
    """What Intake returns after every message (the Orchestrator's port shape)."""

    reply: str  # what to say to the user next
    # The question being asked now (None once complete).
    question: Question | None = None
    complete: bool = False  # profile and watch/booking are finished and confirmed
    has_booking: bool = False  # Q3 = yes: the Confirmation Reader takes over
    profile: UserProfile | None = None
    contacts: tuple[Contact, ...] = ()
    watch: Watch | None = None
    # e.g. "The park hasn't announced its dates for then yet."
    warnings: tuple[str, ...] = ()
