"""The Orchestrator service: owns trips, routes events, and runs the planning graph.

The Orchestrator ONLY routes. It never plans, reads an email, writes a message or talks to the
user: those are the agents' jobs. What it owns is the trip's status (status.py), the rules for
moving between statuses, and the order agents run in (routing.py, graph.py).

Two coordination styles live here (proposal: "orchestration vs choreography"):
  - ORCHESTRATED: booking email -> confirmation -> conditions -> plan -> safety -> review runs
    as one LangGraph run with a bounded review loop and a human approval step.
  - EVENT-DRIVEN: new openings, hike start, and overdue check-ins arrive as `Event`s through
    `handle_event` and are applied once, in the right status, never for a stale plan.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.errors import GraphRecursionError
from langgraph.types import Command

from agents.intake.models import IntakeResult
from schemas import Contact, Event, HikePlan, Opening, UserProfile
from schemas.base import CAMPGROUND_NAMES

from . import guard
from .agents import Agents, AvailabilityBlocked, alert_was_held
from .escalation import EscalationReason, build_escalation
from .events import (
    EVENT_TRIGGERS,
    EventLog,
    make_event,
    opening_found_event,
    plan_revision_of,
)
from .graph import PlanningGraph
from .models import ContactRef
from .plan_notes import plan_notes
from .start_rules import StartRefused, plan_start
from .state import PlanningState, TripRecord
from .status import TERMINAL, TripStatus, assert_transition
from .stores import InMemoryTripStore, InMemoryUserStore, TripStore, UserStore

S = TripStatus
Clock = Callable[[], datetime]

MAX_EMERGENCY_CONTACTS = 2  # proposal; the Check-in Monitor enforces the same limit
HIKING = (S.HIKE_ACTIVE, S.OVERDUE)  # a hike is running: the timer needs its contacts

PARK_NAME = {"yose": "Yosemite National Park", "acad": "Acadia National Park"}


class OrchestratorError(Exception):
    """A request the Orchestrator refuses (wrong status, unknown trip, missing contact...)."""


class UnknownTrip(OrchestratorError):
    pass


class WrongStatus(OrchestratorError):
    pass


@dataclass(frozen=True)
class Applied:
    """The result of `handle_event`: whether it changed anything, and why not if it did not."""

    applied: bool
    reason: str = ""
    trip_id: str | None = None


def _utcnow() -> datetime:
    return datetime.now(UTC)


NO_CONTACT_EMAIL = (
    "None of your emergency contacts has an email address, so a late-hiker alert would reach "
    "nobody. Add an email for at least one contact in your profile before you start a hike."
)


def _emergency_refs(contacts: Sequence[Contact]) -> tuple[ContactRef, ...]:
    """Only an ID and a name: the phone number stays in the user store."""
    return tuple(
        ContactRef(contact_id=c.contact_id, name=c.name)
        for c in contacts
        if c.role == "emergency"
    )


def hike_refs(plan: HikePlan) -> list[str]:
    """The `hike_ref` of every hike in a plan, as used by CheckIn: 'YYYY-MM-DD|trail_id'."""
    return [f"{d.date.isoformat()}|{h.trail_id}" for d in plan.days for h in d.hikes]


class _Serialised:
    """Wraps the Check-in agent so only one call into it runs at a time.

    The Check-in Monitor changes its own records (start, check in, alert), and a tick can be slow
    (it writes and sends the late-hiker alerts, perhaps with an AI call). That is why it has its
    own lock and does NOT run under the Orchestrator's lock: a slow tick must never freeze every
    other request. It also keeps "I'm back" and the tick from changing one record at once.
    """

    def __init__(self, target: Any, lock: threading.RLock) -> None:
        self._target, self._lock = target, lock

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._target, name)
        if not callable(attr):
            return attr

        def call(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                return attr(*args, **kwargs)

        return call


class Orchestrator:
    def __init__(
        self,
        agents: Agents,
        *,
        clock: Clock = _utcnow,
        checkpointer: BaseCheckpointSaver | None = None,
        users: UserStore | None = None,
        store: TripStore | None = None,
        require_contact_email: bool = False,
    ) -> None:
        self.agents = agents
        self.clock = clock
        # True when email is the only real alert channel (set by the app wiring): a contact with
        # no email then cannot be reached by a late-hiker alert.
        self.require_contact_email = require_contact_email
        self.events = EventLog()
        self.users: UserStore = users or InMemoryUserStore()
        self.store: TripStore = store or InMemoryTripStore()
        # Trips saved before a restart come back; each one is kept as it was.
        self.trips: dict[str, TripRecord] = {
            t.trip_id: t for t in self.store.load_all()
        }
        self.graph = PlanningGraph(agents, clock=clock, checkpointer=checkpointer)
        self._lock = threading.RLock()
        # Lock order: the Orchestrator's lock first, then this one. `tick_checkins` takes only this
        # one while it runs, then the Orchestrator's to apply the result, never both the wrong way.
        self._checkin_lock = threading.RLock()
        self._monitor_lock = threading.Lock()
        self._checkin = _Serialised(agents.checkin, self._checkin_lock)

    # ---- trips -----------------------------------------------------------------------
    def create_trip(
        self, trip_id: str | None = None, *, user_id: str | None = None
    ) -> TripRecord:
        with self._lock:
            now = self.clock()
            trip = TripRecord(
                trip_id or f"t-{uuid4().hex[:8]}",
                S.INTAKE,
                user_id=user_id,
                created_at=now,
            )
            self._touch(trip, now)
            self.trips[trip.trip_id] = trip
            return trip

    def get(self, trip_id: str) -> TripRecord:
        try:
            return self.trips[trip_id]
        except KeyError:
            raise UnknownTrip(f"no trip {trip_id!r}") from None

    def plan_notes(self, trip_id: str) -> str | None:
        """Warnings to show beside the plan (e.g. storms right after the hike), or None."""
        trip = self.get(trip_id)
        return plan_notes(trip.safety, trip.plan)

    def owned(self, trip_id: str, user_id: str) -> TripRecord:
        """The trip, only if it belongs to this user. Anyone else gets `UnknownTrip`, the same answer
        as for a trip that does not exist, so nobody can tell whether another user's trip is there."""
        trip = self.get(trip_id)
        if trip.user_id != user_id:
            raise UnknownTrip(f"no trip {trip_id!r}")
        return trip

    def list_trips(self, user_id: str) -> list[TripRecord]:
        """This user's trips, newest first."""
        mine = [t for t in self.trips.values() if t.user_id == user_id]
        return sorted(
            mine,
            key=lambda t: t.created_at or datetime.min.replace(tzinfo=UTC),
            reverse=True,
        )

    def trip_for_watch(self, watch_id: str) -> TripRecord | None:
        return next(
            (
                t
                for t in self.trips.values()
                if t.watch and t.watch.watch_id == watch_id
            ),
            None,
        )

    # ---- intake ----------------------------------------------------------------------
    def handle_intake(self, trip_id: str, message: str) -> IntakeResult:
        """Pass a chat message to Intake. When Intake says it is complete, a trip with a Watch
        starts watching; a user who already has a booking waits for their booking email."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.INTAKE)
            result = self.agents.intake.handle(trip_id, message, trip.user_id)
            if result.profile is not None:
                if trip.user_id is None:
                    trip.user_id = result.profile.user_id
                elif result.profile.user_id != trip.user_id:
                    raise OrchestratorError(
                        "Intake returned a profile for a different user; nothing was saved"
                    )
                trip.profile = result.profile
            if result.contacts:
                trip.contacts = _emergency_refs(result.contacts)
            if trip.user_id is not None and (result.profile or result.contacts):
                self.users.save(
                    trip.user_id,
                    result.profile or self.users.profile(trip.user_id),
                    result.contacts or self.users.contacts(trip.user_id),
                )
            if result.watch is not None:
                trip.watch = result.watch
            if result.complete and trip.profile is not None:
                if trip.watch is not None:
                    self._set(trip, S.WATCHING)
                elif result.has_booking:
                    # Already booked: no watch is needed, so wait for the booking email.
                    self._set(trip, S.AWAITING_BOOKING)
            self._touch(trip)
            return result

    # ---- event-driven half -----------------------------------------------------------
    def handle_event(self, event: Event) -> Applied:
        """Apply one event once. Duplicates, stale events and events that make no sense in the
        trip's current status are ignored and say why."""
        with self._lock:
            if event.event_id in self.events:
                return Applied(False, "duplicate event")
            trip = self._trip_for_event(event)
            if trip is None:
                return Applied(False, "no trip for this event")
            revision = plan_revision_of(event)
            if (
                revision is not None
                and trip.plan is not None
                and revision != trip.plan.revision
            ):
                return Applied(
                    False,
                    f"stale: about revision {revision}, trip is on {trip.plan.revision}",
                    trip.trip_id,
                )
            trigger = EVENT_TRIGGERS[event.type]
            if trip.status not in trigger.valid_in:
                return Applied(
                    False,
                    f"{event.type} is not valid while the trip is {trip.status.value}",
                    trip.trip_id,
                )

            handler = {
                "OpeningFound": self._on_opening_found,
                "ReservationConfirmed": self._on_reservation_confirmed,
                "HikeStarted": self._on_hike_started,
                "CheckInOverdue": self._on_overdue,
                "AlertSent": self._on_alert_sent,
            }.get(event.type)
            if handler is None:  # PlanProposed / SafetyChecked / PlanReviewed
                return Applied(
                    False,
                    "internal event: the planning graph records these itself",
                    trip.trip_id,
                )
            self.events.append(event)  # first, so the trail reads cause-then-effect
            reason = handler(trip, event)
            if reason:
                self.events.remove(event.event_id)
                return Applied(False, reason, trip.trip_id)
            self._touch(trip)
            return Applied(True, "", trip.trip_id)

    def poll_availability(self) -> list[Applied]:
        """One tick of the Availability Monitor (a scheduler calls this every few minutes).
        Each new opening becomes an OpeningFound event. If Recreation.gov blocks us, every
        watching trip pauses and the user is told (CLAUDE.md escalation rule)."""
        # Copy what the Monitor needs under the lock, poll WITHOUT it, then take the lock again to
        # apply the result. The real Monitor waits between requests and retries after errors, so
        # a poll must never hold up every other API call (same rule as `tick_checkins`).
        with self._lock:
            watches = [
                t.watch
                for t in self.trips.values()
                if t.status == S.WATCHING and t.watch
            ]
        if not watches:
            return []
        now = self.clock()
        with self._monitor_lock:  # one poll at a time: the Monitor keeps its own state
            try:
                openings = self.agents.monitor.poll(watches, now)
            except AvailabilityBlocked:
                openings = None
        with self._lock:
            if openings is None:
                for t in self.trips.values():
                    if (
                        t.status == S.WATCHING and t.watch
                    ):  # still watching, not changed meanwhile
                        self._escalate(t, EscalationReason.AVAILABILITY_BLOCKED)
                return []
            results = []
            for opening in openings:
                trip = self.trip_for_watch(opening.watch_id)
                if trip is None or trip.status != S.WATCHING:
                    continue  # the trip moved on or was deleted while the poll ran
                event = opening_found_event(opening, trip.trip_id, now)
                results.append(self.handle_event(event))
            return results

    def _on_opening_found(self, trip: TripRecord, event: Event) -> str:
        opening = event.payload
        assert isinstance(opening, Opening)
        if trip.watch is None:
            return "trip has no watch"
        self._set(trip, S.OPENING_FOUND)
        try:
            alert = self.agents.notifier.notify_opening(
                opening, trip.watch, self.clock()
            )
        except Exception as err:  # noqa: BLE001 - a failed alert must never crash the trip
            held = alert_was_held(err)
            self._escalate(
                trip,
                EscalationReason.NOTIFY_FAILED,
                {
                    "campground": CAMPGROUND_NAMES.get(
                        opening.campground_id, str(opening.campground_id)
                    ),
                    "site": opening.site_name,
                    "arrival": opening.start_date.isoformat(),
                    "departure": opening.end_date.isoformat(),
                    "why": "held_quiet_hours" if held else "send_failed",
                },
                extra_message=_opening_note(opening, held),
            )
            return "the alert was held" if held else "the alert could not be sent"
        trip.opening = opening
        self.events.append(
            make_event(
                "AlertSent",
                alert,
                correlation_id=trip.trip_id,
                producer="notifier",
                now=self.clock(),
                seq=alert.alert_id,
            )
        )
        self._set(trip, S.AWAITING_BOOKING)
        return ""

    def _on_reservation_confirmed(self, trip: TripRecord, event: Event) -> str:
        reservation = event.payload
        if getattr(reservation, "trip_id", None) != trip.trip_id:
            return "reservation is for a different trip"
        if not reservation.is_fully_confirmed:  # type: ignore[union-attr]
            return "not every field has been confirmed by the user"
        trip.reservation = reservation  # type: ignore[assignment]
        if trip.status == S.ESCALATED:
            self._set(trip, S.AWAITING_CONFIRMATION)
        self._run(trip, "confirmed", announce=False)  # this event IS the announcement
        return ""

    def _on_hike_started(self, trip: TripRecord, event: Event) -> str:
        self._start_hike(trip, event.payload.hike_ref)  # type: ignore[union-attr]
        return ""

    def _on_overdue(self, trip: TripRecord, event: Event) -> str:
        check_in = event.payload
        trip.check_ins[check_in.hike_ref] = check_in  # type: ignore[union-attr]
        self._set(
            trip, S.OVERDUE
        )  # the monitor alerts contacts itself; nothing waits for the user
        return ""

    def _on_alert_sent(self, trip: TripRecord, event: Event) -> str:
        return ""

    def _trip_for_event(self, event: Event) -> TripRecord | None:
        p: Any = event.payload
        if hasattr(p, "watch_id"):
            return self.trip_for_watch(p.watch_id)
        return self.trips.get(getattr(p, "trip_id", ""))

    def tick_checkins(self) -> list[Applied]:
        """One tick of the Check-in timer (a scheduler calls this every minute). Each check-in
        that went overdue becomes a CheckInOverdue event. The monitor alerts contacts by itself;
        the Orchestrator only keeps the trip's status in step, and never waits for the user."""
        now = self.clock()
        # The slow part (alerting contacts) runs WITHOUT the Orchestrator's lock, so the API keeps
        # answering while an alert is being written and sent.
        overdue = self._checkin.tick(now)
        with self._lock:
            out = []
            for check_in in overdue:
                if check_in.status not in ("overdue", "escalated"):
                    continue
                # The monitor moves to "escalated" once contacts are alerted. The event
                # announces that the hike went overdue, and the contract (#4) requires that
                # status on a CheckInOverdue payload.
                announced = check_in.model_copy(update={"status": "overdue"})
                event = make_event(
                    "CheckInOverdue",
                    announced,
                    correlation_id=check_in.trip_id,
                    producer="checkin_monitor",
                    now=now,
                    seq=f"{check_in.hike_ref}|{check_in.status}",
                )
                applied = self.handle_event(event)
                out.append(applied)
                trip = self.trips.get(check_in.trip_id)
                if (
                    applied.applied
                    and trip is not None
                    and trip.status in (S.HIKE_ACTIVE, S.OVERDUE)
                ):
                    # The event says "overdue" (the contract). The trip keeps the monitor's own
                    # status, so the page can tell "overdue" from "contacts already alerted".
                    trip.check_ins[check_in.hike_ref] = check_in
                    self._touch(trip)
            return out

    # ---- daily housekeeping (a scheduler calls this once a day) -------------------------
    def expire_watches(self) -> list[str]:
        """End the trips whose watch can never match any more: the last day wanted has passed and
        nothing opened up. The trip becomes `cancelled`, which also deletes what Intake saved
        about it (CLAUDE.md: delete personal data after the trip). One day of margin, because the
        campground's date can be a day behind UTC. Returns the ended trip IDs."""
        with self._lock:
            today = self.clock().date() - timedelta(days=1)
            ended = []
            for trip in list(self.trips.values()):
                if (
                    trip.status == S.WATCHING
                    and trip.watch is not None
                    and trip.watch.end_date < today
                ):
                    self._set(trip, S.CANCELLED)
                    self._cleanup(trip)
                    self._touch(trip)
                    ended.append(trip.trip_id)
            return ended

    def housekeeping(self) -> dict[str, int]:
        """Once a day: end expired watches, and delete Intake chats nobody finished in 30 days.
        One failing step never stops the other."""
        done = {"watches_ended": 0, "chats_deleted": 0}
        try:
            done["watches_ended"] = len(self.expire_watches())
        finally:
            done["chats_deleted"] = int(self.agents.intake.forget_unfinished() or 0)
        return done

    # ---- booking email -> plan (orchestrated half) -----------------------------------
    def submit_booking_email(self, trip_id: str, email_text: str) -> TripRecord:
        """The user pastes or forwards their booking email. The Confirmation Reader extracts a
        DRAFT reservation; nothing is planned until the user confirms every field."""
        with self._lock:
            trip = self.get(trip_id)
            if trip.profile is None:
                raise WrongStatus("finish intake first: we need the user's profile")
            self._set(trip, S.READING_EMAIL)
            self._run(trip, "email", email_text=email_text)
            return trip

    def confirm(
        self,
        trip_id: str,
        confirmed_fields: Sequence[str] = (),
        corrections: dict[str, Any] | None = None,
        cancel: bool = False,
    ) -> TripRecord:
        """The human-approval step: the user confirms (and may correct) booking fields. Planning
        starts only once all six are confirmed."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.AWAITING_CONFIRMATION)
            answer = {
                "confirmed_fields": list(confirmed_fields),
                "corrections": corrections or {},
                "cancel": cancel,
            }
            self._resume(trip, answer)
            return trip

    def replan(self, trip_id: str, reason: str = "") -> TripRecord:
        """Plan again with fresh data (for example, a storm moved in). Keeps the confirmed
        reservation; the plan gets the next revision number."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.PLAN_READY, S.ESCALATED)
            if trip.reservation is None or not trip.reservation.is_fully_confirmed:
                raise WrongStatus("there is no confirmed reservation to plan for")
            self._set(trip, S.PLANNING)
            self._run(trip, "replan", feedback=(reason,) if reason else ())
            return trip

    def resolve_escalation(
        self, trip_id: str, choice: TripStatus, **kwargs: Any
    ) -> TripRecord:
        """The user decides what to do after an escalation (the choices are in
        `trip.escalation.resume_to`)."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.ESCALATED)
            if trip.escalation is None or choice not in trip.escalation.resume_to:
                raise WrongStatus(
                    f"{choice.value!r} is not one of the choices for this escalation"
                )
            if choice == S.CANCELLED:
                return self.cancel(trip_id)
            if choice == S.PLANNING:
                return self.replan(trip_id, kwargs.get("reason", ""))
            trip.escalation = None
            self._set(trip, choice)
            self._touch(trip)
            return trip

    # ---- contacts' emails ------------------------------------------------------------
    def contacts_without_email(self, trip: TripRecord) -> list[str]:
        """Names of the emergency contacts a late-hiker alert cannot reach by email. Empty unless
        email is the only real alert channel (`require_contact_email`)."""
        if not self.require_contact_email:
            return []
        missing = []
        for ref in trip.contacts:
            contact = self.users.contact(ref.contact_id)
            if contact is None or not contact.email:
                missing.append(ref.name)
        return missing

    def email_blocks_start(self, trip: TripRecord) -> bool:
        """No emergency contact has an email, so an alert would reach nobody."""
        return bool(trip.contacts) and len(self.contacts_without_email(trip)) == len(
            trip.contacts
        )

    def contact_warnings(self, trip: TripRecord) -> list[str]:
        return [
            f"{name} has no email address, so a late-hiker alert cannot reach them."
            for name in self.contacts_without_email(trip)
        ]

    # ---- hikes -----------------------------------------------------------------------
    def start_hike(self, trip_id: str, hike_ref: str) -> TripRecord:
        with self._lock:
            trip = self.get(trip_id)
            self._start_hike(trip, hike_ref)
            return trip

    def _start_hike(self, trip: TripRecord, hike_ref: str) -> None:
        self._require(trip, S.PLAN_READY)
        if trip.plan is None or trip.reservation is None or trip.profile is None:
            raise WrongStatus("there is no approved plan to start")
        if not trip.reservation.is_fully_confirmed:
            raise WrongStatus("the booking has not been confirmed")
        if (
            trip.review is None
            or trip.review.verdict != "approved"
            or trip.review.plan_revision != trip.plan.revision
        ):
            raise WrongStatus("the current plan has not been approved")
        if not trip.contacts:  # Intake O1: no contact, no "Start hike"
            raise WrongStatus("add an emergency contact before starting a hike")
        if self.email_blocks_start(trip):
            raise WrongStatus(NO_CONTACT_EMAIL)
        found = next(
            (
                (d, h)
                for d in trip.plan.days
                for h in d.hikes
                if f"{d.date.isoformat()}|{h.trail_id}" == hike_ref
            ),
            None,
        )
        if found is None:
            raise WrongStatus(f"{hike_ref!r} is not a hike in the current plan")
        day, hike = found
        sun = next((c for c in trip.conditions if c.date == day.date), None)
        if (
            sun is None
        ):  # sunset sets the latest time contacts are alerted (Check-in rule)
            raise WrongStatus("there are no sun times for that day; plan again first")
        now = self.clock()
        try:  # the timer runs on when the hiker really starts (see start_rules.py)
            start = plan_start(
                day.date, hike.start_time, hike.expected_return, sun.sunset, now
            )
        except StartRefused as err:
            raise WrongStatus(str(err)) from err
        check_in = self._checkin.start_hike(
            trip_id=trip.trip_id,
            hike_ref=hike_ref,
            hiker_ref=trip.profile.user_id,
            expected_return_at=start.expected_return_at,
            contacts=trip.contacts,
            hiker_name=trip.profile.display_name,
            trail_name=hike.name,
            park_name=PARK_NAME[_park_of(trip)],
            trailhead=f"{hike.name} trailhead",
            start_time=start.start_time,
            sunset=sun.sunset,
            now=now,
        )
        trip.check_ins[hike_ref] = check_in
        self.events.append(
            make_event(
                "HikeStarted",
                check_in,
                correlation_id=trip.trip_id,
                producer="user",
                now=now,
                seq=hike_ref,
            )
        )
        self._set(trip, S.HIKE_ACTIVE)
        self._touch(trip)

    def check_in(self, trip_id: str, hike_ref: str) -> TripRecord:
        """The hiker taps 'I'm back'. Works even when the hiker is already overdue."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.HIKE_ACTIVE, S.OVERDUE)
            now = self.clock()
            trip.check_ins[hike_ref] = self._checkin.check_in(
                trip.trip_id, hike_ref, now
            )
            done = trip.plan is not None and all(
                (ci := trip.check_ins.get(ref)) is not None
                and ci.status == "checked_in"
                for ref in hike_refs(trip.plan)
            )
            if done:
                self._set(trip, S.COMPLETED)
                self._cleanup(trip)
            else:
                self._set(trip, S.PLAN_READY)
            self._touch(trip)
            return trip

    def extend_return(
        self, trip_id: str, hike_ref: str, new_return: datetime
    ) -> TripRecord:
        """Move the planned return time later (for example after a weather change). Only
        before contacts are alerted; the Check-in Monitor enforces that."""
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.HIKE_ACTIVE, S.OVERDUE)
            current = trip.check_ins.get(hike_ref)
            if current is not None and current.status == "escalated":
                raise WrongStatus(
                    "Your emergency contacts have already been sent an alert: tap "
                    "'I'm back' so they get an all-clear"
                )
            trip.check_ins[hike_ref] = self._checkin.extend(
                trip.trip_id, hike_ref, new_return, self.clock()
            )
            self._set(trip, S.HIKE_ACTIVE)
            self._touch(trip)
            return trip

    def finish_trip(self, trip_id: str) -> TripRecord:
        with self._lock:
            trip = self.get(trip_id)
            self._require(trip, S.PLAN_READY)
            self._set(trip, S.COMPLETED)
            self._cleanup(trip)
            self._touch(trip)
            return trip

    def cancel(self, trip_id: str) -> TripRecord:
        with self._lock:
            trip = self.get(trip_id)
            if trip.status in TERMINAL:
                return trip
            if trip.status in (S.HIKE_ACTIVE, S.OVERDUE):
                raise WrongStatus(
                    "tap 'I'm back' first: cancelling now would stop the late-hiker alert"
                )
            self._set(trip, S.CANCELLED)
            self._cleanup(trip)
            self._touch(trip)
            return trip

    # ---- the user's profile, and deleting the account -----------------------------------
    def update_profile(
        self, user_id: str, profile: UserProfile, contacts: Sequence[Contact]
    ) -> list[TripRecord]:
        """The profile screen: the one place contacts change. Returns the user's trips that
        were updated. Rules:
          - at most 2 emergency contacts
          - while a hike is running, no emergency contact may be removed (the timer would lose
            someone to alert); their details may change
        """
        with self._lock:
            if profile.user_id != user_id or any(
                c.user_id != user_id for c in contacts
            ):
                raise OrchestratorError(
                    "the profile and contacts must belong to this user"
                )
            refs = _emergency_refs(contacts)
            if len(refs) > MAX_EMERGENCY_CONTACTS:
                raise OrchestratorError(
                    f"at most {MAX_EMERGENCY_CONTACTS} emergency contacts"
                )
            mine = [t for t in self.trips.values() if t.user_id == user_id]
            if any(t.status in HIKING for t in mine):
                kept = {r.contact_id for r in refs}
                dropped = {
                    c.contact_id
                    for c in self.users.contacts(user_id)
                    if c.role == "emergency"
                } - kept
                if dropped:
                    raise WrongStatus(
                        "a hike is running: tap 'I'm back' before removing an emergency contact"
                    )
            self.users.save(user_id, profile, contacts)
            changed = []
            for trip in mine:
                if trip.status in TERMINAL:
                    continue
                trip.profile, trip.contacts = profile, refs
                self._touch(trip)
                changed.append(trip)
            return changed

    def delete_user(self, user_id: str) -> int:
        """Delete the account and everything stored for it: trips, saved planning progress,
        check-ins, profile and contacts. Returns how many trips were deleted.

        Refused while a hike is running: deleting would silently stop the late-hiker alert, so
        the user checks in first. Watches stop with their trips.
        """
        with self._lock:
            mine = [t for t in self.trips.values() if t.user_id == user_id]
            if any(t.status in HIKING for t in mine):
                raise WrongStatus(
                    "a hike is running: tap 'I'm back' before deleting your account"
                )
            for trip in mine:
                self._cleanup(trip)
                del self.trips[trip.trip_id]
                self.store.delete(trip.trip_id)
            self.users.delete(user_id)
            return len(mine)

    # ---- the graph runner ------------------------------------------------------------
    def _config(self, trip: TripRecord) -> dict[str, Any]:
        return {
            "configurable": {"thread_id": f"{trip.trip_id}:{trip.runs}"},
            "recursion_limit": guard.RECURSION_LIMIT,
        }

    def _run(
        self,
        trip: TripRecord,
        entry: str,
        *,
        email_text: str = "",
        feedback: tuple[str, ...] = (),
        announce: bool = True,
    ) -> None:
        trip.runs += 1
        assert trip.profile is not None
        initial: PlanningState = {
            "trip_id": trip.trip_id,
            "run": trip.runs,
            "entry": entry,  # type: ignore[typeddict-item]
            "profile": trip.profile,
            "status": trip.status,
            "feedback": feedback,
            "revision": trip.plan.revision if trip.plan else 0,
            "events": [],
            "steps": [],
            "status_log": [],
            "announce": announce,
        }
        if email_text:
            initial["email_text"] = email_text
        if trip.reservation is not None:
            initial["reservation"] = trip.reservation
        self._invoke(trip, initial)

    def _resume(self, trip: TripRecord, answer: dict[str, Any]) -> None:
        self._invoke(trip, Command(resume=answer))

    def _invoke(self, trip: TripRecord, payload: Any) -> None:
        config = self._config(trip)
        try:
            values = self.graph.app.invoke(payload, config)
        except GraphRecursionError:
            values = dict(self.graph.app.get_state(config).values)
            self._escalate(
                trip,
                EscalationReason.LOOP_GUARD,
                {"guard": "recursion_limit"},
                from_status=values.get("status"),
            )
            return
        self._apply(trip, values)

    def _apply(self, trip: TripRecord, values: dict[str, Any]) -> None:
        """Copy the graph's result onto the trip and record its events."""
        for event in values.get("events", []):
            self.events.append(event)
        for key in ("reservation", "plan", "safety", "review", "conditions"):
            if key in values:
                setattr(trip, key, values[key])
        trip.pending = values.get("pending") if values.get("__interrupt__") else None
        escalation = values.get("escalation")
        trip.escalation = escalation
        new_status = values.get("status")
        if new_status is not None and new_status != trip.status:
            now = self.clock()
            for status in values.get("status_log", []) or [new_status]:
                if status != trip.status:
                    assert_transition(trip.status, status)
                    trip.status = status
                    trip.history.append((now, status))
        if trip.status in TERMINAL:
            self._cleanup(trip)
        self._touch(trip)

    # ---- small helpers ---------------------------------------------------------------
    def _require(self, trip: TripRecord, *allowed: TripStatus) -> None:
        if trip.status not in allowed:
            names = " or ".join(s.value for s in allowed)
            raise WrongStatus(
                f"trip {trip.trip_id} is {trip.status.value!r}; this needs {names!r}"
            )

    def _set(self, trip: TripRecord, new: TripStatus) -> None:
        if new != trip.status:
            assert_transition(trip.status, new)
            trip.status = new
            trip.history.append((self.clock(), new))

    def _touch(self, trip: TripRecord, now: datetime | None = None) -> None:
        trip.updated_at = now or self.clock()
        if not trip.history:
            trip.history.append((trip.updated_at, trip.status))
        self.store.save(trip)

    def _escalate(
        self,
        trip: TripRecord,
        reason: EscalationReason,
        details: dict[str, str] | None = None,
        from_status: TripStatus | None = None,
        extra_message: str = "",
    ) -> None:
        if from_status is not None and from_status != trip.status:
            trip.status = from_status
        self._set(trip, S.ESCALATED)
        trip.escalation = build_escalation(reason, self.clock(), details, extra_message)
        self._touch(trip)

    def _cleanup(self, trip: TripRecord) -> None:
        """Privacy: delete what we no longer need once a trip ends (CLAUDE.md)."""
        self._checkin.forget_trip(trip.trip_id)
        # Intake keeps the chat (name, phone, email) until told to forget it.
        self.agents.intake.forget(trip.trip_id)
        trip.pending = None
        for run in range(1, trip.runs + 1):
            self.graph.checkpointer.delete_thread(f"{trip.trip_id}:{run}")


def _park_of(trip: TripRecord) -> str:
    from .models import PARK_OF

    assert trip.reservation is not None
    return PARK_OF[trip.reservation.campground_id]


__all__ = [
    "Applied",
    "Orchestrator",
    "OrchestratorError",
    "UnknownTrip",
    "WrongStatus",
    "hike_refs",
]


def _opening_note(opening: Opening, held: bool) -> str:
    """Which site the failed alert was about, in plain words, so the user can look for it."""
    what = (
        f"The opening was {CAMPGROUND_NAMES.get(opening.campground_id, 'a campground')}, "
        f"site {opening.site_name}, {opening.start_date:%b} {opening.start_date.day} to "
        f"{opening.end_date:%b} {opening.end_date.day} ({opening.nights} "
        f"night{'s' if opening.nights != 1 else ''}). "
    )
    why = (
        "We did not text you because it is quiet hours and we have no email address for you. "
        if held
        else ""
    )
    return (what + why + "It may be gone by now, so check Recreation.gov.").strip()
