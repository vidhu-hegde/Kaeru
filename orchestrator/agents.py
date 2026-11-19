"""The 10 agents and the ports the Orchestrator calls them through.

Each agent is an owner's code behind a small interface (a "port"). The Orchestrator only knows
these interfaces, so a stub, a fake or the real agent can be plugged in without changing the
graph (CLAUDE.md: other people's agents are used through their stub or a fake; we never edit
their folder). Stubs live in `orchestrator/stubs.py`; real adapters are in `orchestrator/adapters.py`.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol

from agents.intake.models import IntakeResult
from schemas import (
    Alert,
    CheckIn,
    Conditions,
    ConfirmationResult,
    HikePlan,
    Opening,
    Reservation,
    ReviewResult,
    SafetyResult,
    UserProfile,
    Watch,
)

from .models import ContactRef


class AgentName(StrEnum):
    ORCHESTRATOR = "orchestrator"
    INTAKE = "intake"
    AVAILABILITY_MONITOR = "availability_monitor"
    NOTIFIER = "notifier"
    CONFIRMATION_READER = "confirmation_reader"
    CONDITIONS = "conditions"
    TRIP_PLANNER = "trip_planner"
    SAFETY_CHECKER = "safety_checker"
    REVIEWER = "reviewer"
    CHECKIN_MONITOR = "checkin_monitor"


class DataUnavailable(Exception):
    """A data source is down or too old. The Orchestrator turns this into a 'data may be out
    of date' escalation instead of planning as if the data were fresh (CLAUDE.md)."""


class AvailabilityBlocked(Exception):
    """Recreation.gov rate-limited or blocked us: back off, pause the watch, tell the user."""


class AlertHeld(Exception):
    """The Notifier held a campsite alert back on purpose (quiet hours, and the contact has no
    email), so nothing was sent. The Orchestrator tells the user why. Any other exception from
    `notify_opening` means the alert could not be sent. For now an exception whose message starts
    with "alert held: quiet hours" counts too, which is what the Notifier raises for that case."""


def alert_was_held(err: Exception) -> bool:
    return isinstance(err, AlertHeld) or str(err).startswith("alert held: quiet hours")


class NoSafeHikes(Exception):
    """The Trip Planner found no hike that passes the safety rules for these dates.

    This is an answer for the user, not a crash. The real Planner raises its own class with the
    same name (`agents.planner.NoSafeHikes`), so the graph recognises either one.
    """


def is_no_safe_hikes(err: BaseException) -> bool:
    return isinstance(err, NoSafeHikes) or type(err).__name__ == "NoSafeHikes"


# ---- the ports ---------------------------------------------------------------------------
class IntakeAgent(Protocol):
    """Intake (Sahana)."""

    def handle(
        self, trip_id: str, message: str, user_id: str | None = None
    ) -> IntakeResult: ...

    def forget(self, trip_id: str) -> object:
        """Delete the conversation Intake saved (name, phone, email). The Orchestrator calls it
        when a trip ends and on `delete_user`. The return value is ignored."""
        ...

    def forget_unfinished(self) -> int:
        """Delete conversations the user started but never finished and has not touched for 30
        days. The Orchestrator's daily housekeeping calls it. Returns how many were deleted."""
        ...


class AvailabilityMonitor(Protocol):
    def poll(self, watches: Sequence[Watch], now: datetime) -> list[Opening]: ...


class NotifierAgent(Protocol):
    def notify_opening(
        self, opening: Opening, watch: Watch, now: datetime
    ) -> Alert: ...


class ConfirmationReaderAgent(Protocol):
    def read(
        self, trip_id: str, email_text: str, now: datetime
    ) -> ConfirmationResult: ...


class ConditionsAgent(Protocol):
    def get(self, park_code: str, day: date, now: datetime) -> Conditions: ...


@dataclass(frozen=True)
class PlannerRequest:
    trip_id: str
    revision: int  # the HikePlan.revision the Planner must produce
    reservation: Reservation
    profile: (
        UserProfile  # the shared profile has no contacts: the Planner never sees them
    )
    conditions: tuple[Conditions, ...]
    feedback: tuple[
        str, ...
    ] = ()  # reasons from Safety or the Reviewer; empty on revision 1


class TripPlannerAgent(Protocol):
    def plan(self, request: PlannerRequest) -> HikePlan: ...


class SafetyCheckerAgent(Protocol):
    def check(
        self,
        plan: HikePlan,
        conditions: Sequence[Conditions],
        profile: UserProfile,
        now: datetime,
    ) -> SafetyResult: ...


class ReviewerAgent(Protocol):
    def review(
        self,
        plan: HikePlan,
        reservation: Reservation,
        safety: SafetyResult,
        round_number: int,
        now: datetime,
    ) -> ReviewResult: ...


class CheckInPort(Protocol):
    """The Check-in Monitor (Supriya). The timer itself is run by a scheduler, not by us."""

    def start_hike(
        self,
        *,
        trip_id: str,
        hike_ref: str,
        hiker_ref: str,
        expected_return_at: datetime,
        contacts: Sequence[ContactRef],
        hiker_name: str,
        trail_name: str,
        park_name: str,
        trailhead: str,
        start_time: datetime,
        sunset: datetime,
        now: datetime,
    ) -> CheckIn: ...

    # A hike_ref is only "date|trail": two trips can share one. So a check-in is found by the
    # trip AND the hike_ref, never by the hike_ref alone.
    def check_in(self, trip_id: str, hike_ref: str, now: datetime) -> CheckIn: ...

    def extend(
        self,
        trip_id: str,
        hike_ref: str,
        new_expected_return_at: datetime,
        now: datetime,
    ) -> CheckIn: ...

    def tick(self, now: datetime) -> list[CheckIn]:
        """Run the timer once; returns check-ins whose status changed (a scheduler calls this)."""
        ...

    def forget_trip(self, trip_id: str) -> int: ...


@dataclass
class Agents:
    """Everything the Orchestrator needs, by role. Swap any one without touching the graph."""

    intake: IntakeAgent
    monitor: AvailabilityMonitor
    notifier: NotifierAgent
    reader: ConfirmationReaderAgent
    conditions: ConditionsAgent
    planner: TripPlannerAgent
    safety: SafetyCheckerAgent
    reviewer: ReviewerAgent
    checkin: CheckInPort
