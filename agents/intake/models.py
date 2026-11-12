"""What Intake produces: a user profile, contacts and (if there's no booking yet) a Watch.

The field names match the shared formats in PR #4 (schema 2.0.0): `UserProfile`, `Contact` and
`Watch`, including the fields Francesca announced on #5 (`Watch.trip_id`,
`WatchFilters.equipment`, `WatchFilters.vehicle_length_ft`). Until #4 is merged these are
Intake's own copies, so this package doesn't depend on unmerged code. The Orchestrator's adapter
builds the shared objects from them field by field (like the Reviewer and Check-in adapters).

Same rules as the shared formats: frozen, unknown fields rejected.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

FitnessLevel = Literal["beginner", "moderate", "good", "very_good"]
Experience = Literal["rarely", "few_per_year", "monthly", "weekly"]  # O10: few_per_year
Role = Literal["self", "emergency"]
# Same values as the shared Contact.relationship (#4).
Relationship = Literal[
    "parent", "partner", "sibling", "other_family", "friend", "other"
]


class Part(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Provenance(Part):
    source: str
    fetched_at: datetime


class UserProfile(Part):
    """Read by the Planner and Safety. No contact details here on purpose."""

    user_id: str
    display_name: str
    experience: Experience
    fitness_level: FitnessLevel
    recent_longest_miles: float | None = None
    recent_climb_ft: int | None = None  # whole feet, like the shared UserProfile
    provenance: Provenance


class Contact(Part):
    """Read only by the Notifier and the Check-in Monitor."""

    contact_id: str
    user_id: str
    role: Role
    name: str
    relationship: Relationship | None = None  # emergency contacts only
    phone: str | None = None  # US, E.164: +12075551234
    email: str | None = None
    # Has the user told them? Always true or false, like the shared Contact; False for "self".
    informed: bool = False
    provenance: Provenance


class WatchFilters(Part):
    site_types: tuple[str, ...] = ()
    min_people: int | None = Field(default=None, ge=1)
    accessible: bool | None = None
    loops: tuple[str, ...] = ()
    equipment: tuple[str, ...] = ()  # announced on #5 (O9)
    vehicle_length_ft: int | None = None  # announced on #5 (O9)


class QuietHours(Part):
    start: time
    end: time
    timezone: str


class Watch(Part):
    watch_id: str
    trip_id: str  # announced on #5
    nickname: str
    campground_ids: tuple[int, ...] = Field(min_length=1)
    start_date: date
    end_date: date
    min_nights: int = Field(ge=1)
    filters: WatchFilters = WatchFilters()
    contact_ref: str  # the user's own Contact (role "self")
    quiet_hours: QuietHours | None = None
    active: bool = True
    provenance: Provenance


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
