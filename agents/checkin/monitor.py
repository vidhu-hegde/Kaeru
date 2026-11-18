"""Check-in Monitor: the server-side timer that alerts emergency contacts if a hiker is late.

How it works (all on the server, so it works even when the hiker has no phone signal):

    start_hike  ->  pending      "be back by 15:00"
    tick at 15:00   reminder     the hiker gets "Are you back? Tap I'm back."
    tick after 15:00  overdue    late, but inside the grace period: no alarm yet
    tick after 15:00 + grace  escalated   every emergency contact is alerted, once
    check_in (any time)  checked_in   if contacts were alerted, they get an all-clear

`tick(now)` is called by a scheduler every minute (APScheduler, wired up with the app). Time
is always passed in, so tests can move the clock instead of waiting.

Rules from CLAUDE.md that apply here:
  - Late-hiker alerts do NOT wait for quiet hours.
  - The app alerts contacts, never rescue services.
  - Store as little location data as possible; `forget_trip` deletes it after the trip.
  - Never alert the same person twice for the same hike (idempotency key).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal, Protocol

from . import messages

log = logging.getLogger(__name__)

# Team choice (README): how long after the planned return we wait before alerting contacts.
# People stop for breaks and photos, and longer hikes drift more, so longer hikes get more.
SHORT_HIKE_MAX_MINUTES = 180  # 3 hours or less counts as a short hike
SHORT_HIKE_GRACE_MINUTES = 60
LONG_HIKE_GRACE_MINUTES = 120
MAX_CONTACTS = 2  # proposal: up to 2 emergency contacts

Status = Literal["pending", "checked_in", "overdue", "escalated"]
MessageKind = Literal[
    "checkin_reminder", "late_hiker", "all_clear", "off_route_warning"
]


@dataclass(frozen=True)
class Contact:
    """An emergency contact. Only an ID here; the phone number is looked up at send time."""

    contact_ref: str
    name: str


@dataclass(frozen=True)
class HikeDetails:
    """What the contacts are told. The plan only: no live location is ever stored."""

    hiker_name: str
    trail_name: str
    park_name: str
    trailhead: str  # e.g. "Happy Isles trailhead, Yosemite Valley"
    start_time: datetime


@dataclass(frozen=True)
class CheckInRecord:
    """Same fields as the shared CheckIn format, plus what the monitor needs to alert."""

    trip_id: str
    hike_ref: str
    hiker_ref: str
    expected_return_at: datetime
    grace_minutes: int
    status: Status
    contacts: tuple[Contact, ...]
    details: HikeDetails
    checked_in_at: datetime | None = None
    reminded: bool = False
    # Sunset on the hike day. Contacts are alerted by sunset at the latest (review on #12).
    sunset: datetime | None = None
    # The last wrong turn the off-route check saw: when the hiker left the trail, and when
    # they came back (None = not back yet). Times only, never coordinates; they go into the
    # late-hiker alert so contacts know.
    off_route_since: datetime | None = None
    off_route_until: datetime | None = None

    @property
    def alert_at(self) -> datetime:
        """When contacts are alerted: planned return + grace, but no later than sunset.

        Searching after dark is much harder, so on a long hike that would otherwise alert after
        sunset, contacts hear at sunset instead. Never before the planned return time.
        """
        after_grace = self.expected_return_at + timedelta(minutes=self.grace_minutes)
        if self.sunset is None or self.sunset >= after_grace:
            return after_grace
        return max(self.sunset, self.expected_return_at)

    def contract_fields(self, now: datetime) -> dict[str, object]:
        """Fields for the shared CheckIn format: `CheckIn(**record.contract_fields(now))`."""
        return {
            "trip_id": self.trip_id,
            "hike_ref": self.hike_ref,
            "expected_return_at": self.expected_return_at,
            "grace_minutes": self.grace_minutes,
            "status": self.status,
            "checked_in_at": self.checked_in_at,
            "provenance": {"source": "check-in timer", "fetched_at": now},
        }


@dataclass(frozen=True)
class Message:
    """One message for the Notifier to send. Maps onto the shared Alert format."""

    kind: MessageKind
    recipient_ref: str
    body: str
    related_id: str  # the hike_ref
    idempotency_key: str
    created_at: datetime


class Notifier(Protocol):
    """Francesca's Notifier sends messages. Tests use a fake that records them."""

    def send(self, message: Message) -> None: ...


class Store(Protocol):
    """Where check-ins are kept. In memory for now; Postgres later (App and DevOps)."""

    def get(self, hike_ref: str) -> CheckInRecord | None: ...
    def put(self, record: CheckInRecord) -> None: ...
    def active(self) -> Iterable[CheckInRecord]: ...
    def delete_trip(self, trip_id: str) -> int: ...


class MemoryStore:
    def __init__(self) -> None:
        self._records: dict[str, CheckInRecord] = {}

    def get(self, hike_ref: str) -> CheckInRecord | None:
        return self._records.get(hike_ref)

    def put(self, record: CheckInRecord) -> None:
        self._records[record.hike_ref] = record

    def active(self) -> Iterable[CheckInRecord]:
        return [r for r in self._records.values() if r.status != "checked_in"]

    def delete_trip(self, trip_id: str) -> int:
        gone = [k for k, r in self._records.items() if r.trip_id == trip_id]
        for k in gone:
            del self._records[k]
        return len(gone)


class CheckInError(ValueError):
    """A request the monitor refuses (for example, starting a hike with no contact)."""


def hike_ref_for(day: str, trail_id: str) -> str:
    """The hike_ref format used in the shared CheckIn example: "2027-06-12|yose-mist-vernal"."""
    return f"{day}|{trail_id}"


def grace_for(start: datetime, expected_return: datetime) -> int:
    """60 minutes for a hike of 3 hours or less, 120 minutes for a longer one."""
    planned = (expected_return - start).total_seconds() / 60
    if planned <= SHORT_HIKE_MAX_MINUTES:
        return SHORT_HIKE_GRACE_MINUTES
    return LONG_HIKE_GRACE_MINUTES


def _aware(t: datetime, name: str) -> None:
    if t.tzinfo is None:
        raise CheckInError(f"{name} must include a time zone")


# Writes the late-hiker alert: `messages.late_hiker` (fixed template) or, with the shared LLM
# runner, `ai_alert.AIAlertWriter(runner)`, which falls back to the template on any problem.
AlertWriter = Callable[..., str]


class CheckInMonitor:
    def __init__(
        self,
        notifier: Notifier,
        store: Store | None = None,
        alert_writer: AlertWriter | None = None,
    ) -> None:
        self.notifier = notifier
        self.store: Store = store or MemoryStore()
        self.alert_writer: AlertWriter = alert_writer or messages.late_hiker

    # ---- what the hiker does ---------------------------------------------------------
    def start_hike(
        self,
        *,
        trip_id: str,
        hike_ref: str,
        hiker_ref: str,
        expected_return_at: datetime,
        contacts: Sequence[Contact],
        details: HikeDetails,
        now: datetime,
        grace_minutes: int | None = None,
        sunset: datetime | None = None,
    ) -> CheckInRecord:
        """Start the timer.

        `grace_minutes` defaults to 60 or 120 by hike length. `sunset` (from Conditions) makes
        sure contacts are alerted by sunset at the latest (README).
        """
        _aware(expected_return_at, "expected_return_at")
        _aware(now, "now")
        if sunset is not None:
            _aware(sunset, "sunset")
        if not contacts:
            # Intake O1: without a contact there is no one to alert, so no "Start hike".
            raise CheckInError("add an emergency contact before starting a hike")
        if len(contacts) > MAX_CONTACTS:
            raise CheckInError(f"at most {MAX_CONTACTS} emergency contacts")
        if expected_return_at <= now:
            raise CheckInError("the planned return time must be in the future")
        if grace_minutes is None:
            grace_minutes = grace_for(details.start_time, expected_return_at)
        if grace_minutes < 0:
            raise CheckInError("grace_minutes can't be negative")
        existing = self.store.get(hike_ref)
        if existing and existing.status != "checked_in":
            raise CheckInError("this hike has already started")
        record = CheckInRecord(
            trip_id=trip_id,
            hike_ref=hike_ref,
            hiker_ref=hiker_ref,
            expected_return_at=expected_return_at,
            grace_minutes=grace_minutes,
            status="pending",
            contacts=tuple(contacts),
            details=details,
            sunset=sunset,
        )
        self.store.put(record)
        return record

    def check_in(self, hike_ref: str, now: datetime) -> CheckInRecord:
        """The hiker taps "I'm back". Works at any time, even after contacts were alerted."""
        _aware(now, "now")
        record = self._get(hike_ref)
        if record.status == "checked_in":
            return record  # pressing twice is harmless
        if record.status == "escalated":
            for contact in record.contacts:
                # The hiker is safe either way: a failed all-clear never stops the check-in.
                self._try_send(
                    record,
                    "all_clear",
                    contact.contact_ref,
                    messages.all_clear(record.details, contact.name, now),
                    now,
                )
        done = replace(record, status="checked_in", checked_in_at=now)
        self.store.put(done)
        return done

    def extend(
        self, hike_ref: str, new_expected_return_at: datetime, now: datetime
    ) -> CheckInRecord:
        """The hiker moves the return time later (e.g. the plan changed for weather).

        Only before contacts are alerted; after that, the hiker checks in instead.
        """
        _aware(new_expected_return_at, "new_expected_return_at")
        record = self._get(hike_ref)
        if record.status not in ("pending", "overdue"):
            raise CheckInError(
                f"can't change the return time when status is {record.status}"
            )
        if new_expected_return_at <= now:
            raise CheckInError("the new return time must be in the future")
        updated = replace(
            record,
            expected_return_at=new_expected_return_at,
            status="pending",
            reminded=False,
        )
        self.store.put(updated)
        return updated

    # ---- the timer -------------------------------------------------------------------
    def tick(self, now: datetime) -> list[CheckInRecord]:
        """Run every minute. Returns the check-ins that changed."""
        _aware(now, "now")
        changed: list[CheckInRecord] = []
        for record in list(self.store.active()):
            updated = self._advance(record, now)
            if updated != record:
                self.store.put(updated)
                changed.append(updated)
        return changed

    def _advance(self, record: CheckInRecord, now: datetime) -> CheckInRecord:
        if record.status == "escalated" or now < record.expected_return_at:
            return record
        # Every message is tried on its own (#66): the hiker's reminder failing never stops
        # the contacts' alert, and one contact failing never stops the others.
        if not record.reminded:
            sent = self._try_send(
                record,
                "checkin_reminder",
                record.hiker_ref,
                messages.reminder(record.details, record.alert_at),
                now,
            )
            record = replace(record, reminded=sent)  # not sent: tried again next tick
        if now < record.alert_at:
            return replace(record, status="overdue")
        reached = 0
        for contact in record.contacts:
            reached += self._try_send(
                record,
                "late_hiker",
                contact.contact_ref,
                self._alert_text(
                    record.details,
                    contact.name,
                    record.expected_return_at,
                    record.off_route_since,
                    record.off_route_until,
                ),
                now,
            )
        if not reached:
            # Nobody got the alert: stay overdue so the next tick (a minute later) tries again.
            return replace(record, status="overdue")
        return replace(record, status="escalated")

    # ---- off-route check (demo: replayed GPS) -----------------------------------------
    def off_route(
        self, hike_ref: str, away_since: datetime, distance_m: float, now: datetime
    ) -> CheckInRecord:
        """The off-route check saw the hiker leave the trail: warn the hiker, once per episode.

        Contacts are not alerted for this alone: GPS can be wrong and people take side paths.
        They are alerted by the timer if the hiker is also late, and that alert then says
        when the hiker was off the trail.
        """
        _aware(now, "now")
        record = self._get(hike_ref)
        if record.status == "checked_in" or record.off_route_since == away_since:
            return record  # back already, or already warned about this wrong turn
        local = away_since.astimezone(record.expected_return_at.tzinfo)
        # Recorded even if the warning can't be sent, so a later alert still says it.
        self._try_send(
            record,
            "off_route_warning",
            record.hiker_ref,
            messages.off_route(record.details, distance_m, local),
            now,
            episode=away_since.isoformat(),
        )
        updated = replace(record, off_route_since=away_since, off_route_until=None)
        self.store.put(updated)
        return updated

    def back_on_route(
        self, hike_ref: str, back_at: datetime, now: datetime
    ) -> CheckInRecord:
        """The off-route check saw the hiker rejoin the trail. No message; it is recorded so a
        later late-hiker alert says "off the trail from X to Y" instead of "since X".
        """
        _aware(now, "now")
        record = self._get(hike_ref)
        if record.status == "checked_in" or record.off_route_since is None:
            return record
        updated = replace(record, off_route_until=back_at)
        self.store.put(updated)
        return updated

    # ---- privacy ---------------------------------------------------------------------
    def forget_trip(self, trip_id: str) -> int:
        """Delete every check-in for a finished trip (CLAUDE.md: delete after the trip)."""
        return self.store.delete_trip(trip_id)

    # ---- helpers ---------------------------------------------------------------------
    def _get(self, hike_ref: str) -> CheckInRecord:
        record = self.store.get(hike_ref)
        if record is None:
            raise CheckInError(f"no hike started with reference {hike_ref!r}")
        return record

    def _alert_text(
        self,
        details: HikeDetails,
        contact_name: str,
        expected: datetime,
        off_route_since: datetime | None,
        off_route_until: datetime | None,
    ) -> str:
        """The alert text. If the writer fails in any way, the fixed template goes out."""
        args = (details, contact_name, expected, off_route_since, off_route_until)
        try:
            return self.alert_writer(*args)
        except Exception:  # noqa: BLE001 - an alert is never skipped because of the writer
            return messages.late_hiker(*args)

    def _try_send(
        self,
        record: CheckInRecord,
        kind: MessageKind,
        recipient_ref: str,
        body: str,
        now: datetime,
        episode: str | None = None,
    ) -> bool:
        """Send one message; on any failure log it and carry on. True if it went out.

        The log has no phone numbers or message text: only the kind, the hike and the
        contact's reference (an ID, not a number).
        """
        try:
            self._send(record, kind, recipient_ref, body, now, episode)
        except Exception as e:  # noqa: BLE001 - a failed send must never stop the others
            log.warning(
                "check-in %s for %s to %s was not sent (%s)",
                kind,
                record.hike_ref,
                recipient_ref,
                type(e).__name__,
            )
            return False
        return True

    def _send(
        self,
        record: CheckInRecord,
        kind: MessageKind,
        recipient_ref: str,
        body: str,
        now: datetime,
        episode: str | None = None,
    ) -> None:
        # One key per kind, hike, person and planned return: the same alert is never sent
        # twice, but a new return time (extend) can get its own reminder.
        # Off-route warnings are keyed by when the hiker left the trail: one per episode.
        when = episode or record.expected_return_at.isoformat()
        key = f"{kind}|{record.hike_ref}|{recipient_ref}|{when}"
        self.notifier.send(
            Message(kind, recipient_ref, body, record.hike_ref, key, now)
        )
