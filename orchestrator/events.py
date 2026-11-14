"""Events: how event-driven parts (monitor, notifier, check-in) talk to the Orchestrator.

Parts that run on a timer or react to the outside world do not wait inside the graph; they
send an `Event` (schemas.Event), and `Orchestrator.handle_event` routes it (see
`EVENT_TRIGGERS` for which status each event starts from and what it starts).

Two rules make this safe to replay and to run twice:
  - an event is applied ONCE: the log refuses a repeated `event_id` (idempotent);
  - an event about an old plan revision is IGNORED (stale), so a late SafetyChecked for
    revision 1 cannot move a trip that is already on revision 2.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from schemas import (
    Alert,
    CheckIn,
    Event,
    HikePlan,
    Opening,
    Provenance,
    Reservation,
    ReviewResult,
    SafetyResult,
)
from schemas.event import EVENT_PAYLOADS

from .agents import AgentName
from .status import TripStatus

S = TripStatus
A = AgentName


@dataclass(frozen=True)
class Trigger:
    """What an event does: the statuses it is valid in, and the agent it wakes."""

    event_type: str
    valid_in: frozenset[TripStatus]
    wakes: AgentName | None
    note: str


EVENT_TRIGGERS: dict[str, Trigger] = {
    t.event_type: t
    for t in (
        Trigger(
            "OpeningFound",
            frozenset({S.WATCHING, S.AWAITING_BOOKING}),
            A.NOTIFIER,
            "New opening -> Notifier sends the alert. Never alert twice for one opening_id.",
        ),
        Trigger(
            "ReservationConfirmed",
            frozenset({S.AWAITING_CONFIRMATION, S.ESCALATED}),
            A.CONDITIONS,
            "Booking confirmed by the user -> planning starts (Conditions first).",
        ),
        Trigger(
            "PlanProposed",
            frozenset({S.PLANNING}),
            A.SAFETY_CHECKER,
            "A draft plan exists -> Safety checks it.",
        ),
        Trigger(
            "SafetyChecked",
            frozenset({S.SAFETY_CHECK}),
            A.REVIEWER,
            "Pass -> Reviewer. Flag -> back to the Planner.",
        ),
        Trigger(
            "PlanReviewed",
            frozenset({S.REVIEW}),
            None,
            "Approved -> plan ready. Send back -> Planner. Escalate -> tell the user.",
        ),
        Trigger(
            "HikeStarted",
            frozenset({S.PLAN_READY}),
            A.CHECKIN_MONITOR,
            "Hike started -> the Check-in Monitor starts its timer.",
        ),
        Trigger(
            "CheckInOverdue",
            frozenset({S.HIKE_ACTIVE, S.OVERDUE}),
            A.CHECKIN_MONITOR,
            "Late: contacts are alerted by the monitor. Nothing waits for the user.",
        ),
        Trigger(
            "AlertSent",
            frozenset(TripStatus),
            None,
            "Recorded for the trace and the dedupe log; changes no status.",
        ),
    )
}

# The Orchestrator must have a trigger for every event type the shared format defines.
assert set(EVENT_TRIGGERS) == set(EVENT_PAYLOADS), (
    "EVENT_TRIGGERS is out of sync with schemas"
)


def opening_found_event(opening: Opening, trip_id: str, now: datetime) -> Event:
    """The event for one opening. `first_seen_at` is in the id: the same opening seen again on
    the next poll is a duplicate, but a site that was taken and later reopens is a new opening."""
    return make_event(
        "OpeningFound",
        opening,
        correlation_id=trip_id,
        producer="availability_monitor",
        now=now,
        seq=f"{opening.opening_id}|{opening.first_seen_at.isoformat()}",
    )


def make_event(
    event_type: str,
    payload: Opening
    | Reservation
    | HikePlan
    | SafetyResult
    | ReviewResult
    | CheckIn
    | Alert,
    *,
    correlation_id: str,
    producer: str,
    now: datetime,
    seq: int | str,
) -> Event:
    """Build a valid Event. `event_id` is deterministic, so replaying a run reuses the same ids."""
    return Event(
        event_id=f"{correlation_id}:{event_type}:{seq}",
        type=event_type,  # type: ignore[arg-type]
        payload=payload,
        correlation_id=correlation_id,
        producer=producer,
        created_at=now,
        provenance=Provenance(source=f"orchestrator ({producer})", fetched_at=now),
    )


def plan_revision_of(event: Event) -> int | None:
    """The plan revision an event is about, if it has one."""
    p = event.payload
    if isinstance(p, HikePlan):
        return p.revision
    if isinstance(p, SafetyResult | ReviewResult):
        return p.plan_revision
    return None


@dataclass
class EventLog:
    """An append-only record of every event the Orchestrator has applied."""

    _events: dict[str, Event] = field(default_factory=dict)

    def append(self, event: Event) -> bool:
        """Store the event. Returns False (and stores nothing) if its id was seen before."""
        if event.event_id in self._events:
            return False
        self._events[event.event_id] = event
        return True

    def remove(self, event_id: str) -> None:
        self._events.pop(event_id, None)

    def __contains__(self, event_id: str) -> bool:
        return event_id in self._events

    def __iter__(self):
        return iter(self._events.values())

    def __len__(self) -> int:
        return len(self._events)

    def for_correlation(self, correlation_id: str) -> list[Event]:
        return [e for e in self._events.values() if e.correlation_id == correlation_id]

    def types(self, correlation_id: str | None = None) -> list[str]:
        events: Iterable[Event] = (
            self._events.values()
            if correlation_id is None
            else self.for_correlation(correlation_id)
        )
        return [e.type for e in events]
