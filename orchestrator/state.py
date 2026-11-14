"""State: the per-trip record the app keeps, and the state the planning graph passes around."""

from __future__ import annotations

import operator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Literal, TypedDict

from schemas import (
    CheckIn,
    Conditions,
    ConfirmationResult,
    Event,
    HikePlan,
    Opening,
    Reservation,
    ReviewResult,
    SafetyResult,
    UserProfile,
    Watch,
)

from .guard import Step
from .models import ContactRef, Escalation, PendingConfirmation
from .status import TripStatus

Entry = Literal["email", "confirmed", "replan"]


class PlanningState(TypedDict, total=False):
    """What flows through the planning graph (orchestrator/graph.py).

    Lists marked with `operator.add` are APPENDED by every node that returns them, so the
    event trail, the step history and the status log are never overwritten.
    """

    trip_id: str
    run: int  # which planning run of this trip (a re-plan is a new run); keeps event ids unique
    entry: Entry
    email_text: str
    profile: UserProfile
    reader: ConfirmationResult
    reservation: Reservation
    pending: PendingConfirmation
    cancelled: bool
    announce: bool  # emit ReservationConfirmed? False when that event started this run
    confirm_rounds: int
    conditions: tuple[Conditions, ...]
    plan: HikePlan
    safety: SafetyResult
    review: ReviewResult
    feedback: tuple[str, ...]
    revision: int
    send_backs: int
    safety_replans: int
    status: TripStatus
    escalation: Escalation
    outcome: Literal["ready", "escalated", "cancelled"]
    status_log: Annotated[list[TripStatus], operator.add]
    events: Annotated[list[Event], operator.add]
    steps: Annotated[list[Step], operator.add]


@dataclass
class TripRecord:
    """Everything the Orchestrator knows about one trip."""

    trip_id: str
    status: TripStatus
    user_id: str | None = None  # who owns the trip; the API answers 404 to anyone else
    profile: UserProfile | None = None
    contacts: tuple[ContactRef, ...] = ()  # emergency contacts: an ID and a name only
    watch: Watch | None = None
    opening: Opening | None = None
    reservation: Reservation | None = None
    plan: HikePlan | None = None
    safety: SafetyResult | None = None
    review: ReviewResult | None = None
    escalation: Escalation | None = None
    pending: PendingConfirmation | None = None
    check_ins: dict[str, CheckIn] = field(default_factory=dict)  # by hike_ref
    conditions: tuple[
        Conditions, ...
    ] = ()  # the days of the current plan (sun times for check-in)
    runs: int = 0  # planning runs so far (a re-plan starts a new graph thread)
    history: list[tuple[datetime, TripStatus]] = field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
