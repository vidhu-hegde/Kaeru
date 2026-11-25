"""The trip lifecycle as a finite state machine.

One trip = one `TripStatus` at a time. `TRANSITIONS` is the whole rulebook: a move that is not
listed here is a bug and raises `InvalidTransition`. The routing table (routing.py) says who
works in each status; this file says which statuses may follow which.

    intake -> watching -> opening_found -> awaiting_booking -> reading_email
           -> awaiting_confirmation -> confirmed -> planning <-> safety_check -> review
           -> plan_ready <-> hike_active <-> overdue -> completed

`escalated` is the "stop and ask the user" state (CLAUDE.md escalation rules); the user's
answer moves the trip to one of the statuses listed in the Escalation's `resume_to`.
"""

from __future__ import annotations

from enum import StrEnum


class TripStatus(StrEnum):
    INTAKE = "intake"  # profile not finished
    WATCHING = "watching"  # a Watch is active, no opening yet
    OPENING_FOUND = "opening_found"  # an opening was found; the alert is being sent
    AWAITING_BOOKING = (
        "awaiting_booking"  # alert sent; the user books on Recreation.gov
    )
    READING_EMAIL = "reading_email"  # a booking email arrived; the Reader is extracting
    AWAITING_CONFIRMATION = (
        "awaiting_confirmation"  # human step: user confirms each field
    )
    CONFIRMED = "confirmed"  # every field confirmed: planning may start
    PLANNING = "planning"  # the Planner is (re)drafting the hike plan
    SAFETY_CHECK = "safety_check"  # fixed safety rules run on the draft
    REVIEW = "review"  # the Reviewer checks the whole plan
    PLAN_READY = "plan_ready"  # approved plan; waits for the user to start a hike
    HIKE_ACTIVE = "hike_active"  # a hike is running; the check-in timer is on
    OVERDUE = "overdue"  # past the planned return time (contacts alerted after grace)
    ESCALATED = "escalated"  # stopped: the user must decide (see Escalation)
    COMPLETED = "completed"
    CANCELLED = "cancelled"


S = TripStatus

TRANSITIONS: dict[TripStatus, frozenset[TripStatus]] = {
    S.INTAKE: frozenset({S.WATCHING, S.AWAITING_BOOKING, S.READING_EMAIL, S.CANCELLED}),
    S.WATCHING: frozenset({S.OPENING_FOUND, S.READING_EMAIL, S.ESCALATED, S.CANCELLED}),
    S.OPENING_FOUND: frozenset(
        {S.AWAITING_BOOKING, S.WATCHING, S.ESCALATED, S.CANCELLED}
    ),
    S.AWAITING_BOOKING: frozenset(
        {S.READING_EMAIL, S.OPENING_FOUND, S.WATCHING, S.CANCELLED}
    ),
    S.READING_EMAIL: frozenset({S.AWAITING_CONFIRMATION, S.ESCALATED, S.CANCELLED}),
    S.AWAITING_CONFIRMATION: frozenset(
        {S.CONFIRMED, S.READING_EMAIL, S.ESCALATED, S.CANCELLED}
    ),
    S.CONFIRMED: frozenset({S.PLANNING, S.ESCALATED, S.CANCELLED}),
    S.PLANNING: frozenset({S.SAFETY_CHECK, S.ESCALATED, S.CANCELLED}),
    S.SAFETY_CHECK: frozenset({S.REVIEW, S.PLANNING, S.ESCALATED, S.CANCELLED}),
    S.REVIEW: frozenset({S.PLAN_READY, S.PLANNING, S.ESCALATED, S.CANCELLED}),
    S.PLAN_READY: frozenset({S.HIKE_ACTIVE, S.PLANNING, S.COMPLETED, S.CANCELLED}),
    S.HIKE_ACTIVE: frozenset({S.PLAN_READY, S.OVERDUE, S.COMPLETED, S.CANCELLED}),
    S.OVERDUE: frozenset({S.HIKE_ACTIVE, S.PLAN_READY, S.COMPLETED}),
    S.ESCALATED: frozenset(
        {
            S.WATCHING,
            S.READING_EMAIL,
            S.AWAITING_CONFIRMATION,
            S.CONFIRMED,
            S.PLANNING,
            S.PLAN_READY,
            S.CANCELLED,
        }
    ),
    S.COMPLETED: frozenset(),
    S.CANCELLED: frozenset(),
}

TERMINAL = frozenset({S.COMPLETED, S.CANCELLED})


class InvalidTransition(ValueError):
    def __init__(self, old: TripStatus, new: TripStatus) -> None:
        super().__init__(f"a trip cannot go from {old.value!r} to {new.value!r}")
        self.old = old
        self.new = new


def can_transition(old: TripStatus, new: TripStatus) -> bool:
    return new in TRANSITIONS[old]


def assert_transition(old: TripStatus, new: TripStatus) -> None:
    if not can_transition(old, new):
        raise InvalidTransition(old, new)


def reachable_from(start: TripStatus) -> set[TripStatus]:
    """Every status reachable from `start` (used by tests to prove there are no dead states)."""
    seen = {start}
    todo = [start]
    while todo:
        for nxt in TRANSITIONS[todo.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen
