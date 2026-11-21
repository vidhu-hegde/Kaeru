"""The Notifier. Two entry points, one for each kind of caller:

- `notify_opening(opening, watch, now) -> Alert`: the Orchestrator's port (a campsite opened).
- `send(message)`: the Check-in Monitor's port (late hiker, reminder, all clear, off route).

Rules (CLAUDE.md):
- Never twice: the key for an opening is `opening_id|first_seen_at` (same as the Orchestrator's
  event id), so a site that is taken and freed again alerts again, and a repeat does not. A safety
  message uses the Check-in Monitor's key. Each channel is tracked on its own, so a retry only
  repeats the channel that failed.
- Quiet hours apply to campsite alerts only: they go by email right away, or are held (and
  reported as `NotifyFailed`) when there is no email. Safety messages use every channel, any time.
- The link is built by code. The words come from the writer (template, or LLM with a post-check).
- A channel failure is logged and the next channel is tried. If nobody was reached, raise
  `NotifyFailed`: the caller must never believe an alert went out when it did not.
- The log holds no phone numbers, addresses or message text.
"""

from __future__ import annotations

import hashlib
import threading
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from schemas import Alert, Contact, Opening, Provenance, Watch
from schemas.alert import SAFETY_KINDS

from .channels import Channel
from .directory import ContactDirectory
from .errors import ChannelError, NotifyFailed
from .links import booking_link
from .policy import in_quiet_hours, plan_channels
from .sent_log import HistoryRow, SentLog
from .writer import TemplateWriter, Writer, campground_name, dates_short

SOURCE = "notifier"
SAFETY_SUBJECTS = {
    "late_hiker": "TrailMate safety alert: a hiker has not checked in",
    "checkin_reminder": "TrailMate: check-in reminder",
    "all_clear": "TrailMate: all clear",
    "off_route_warning": "TrailMate: off-route warning",
}


def _alert_id(key: str) -> str:
    return "alert-" + hashlib.sha256(key.encode()).hexdigest()[:16]


class Notifier:
    def __init__(
        self,
        directory: ContactDirectory,
        channels: Mapping[str, Channel],
        log: SentLog,
        writer: Writer | None = None,
    ) -> None:
        self.directory = directory
        self.channels: dict[str, Channel] = dict(channels)
        self.log = log
        self.writer: Writer = writer or TemplateWriter()
        self._lock = threading.RLock()  # check-then-send must not interleave

    # ---- campsite openings (Orchestrator port) ---------------------------------------
    def notify_opening(self, opening: Opening, watch: Watch, now: datetime) -> Alert:
        key = (
            f"{opening.opening_id}|{opening.first_seen_at.astimezone(UTC).isoformat()}"
        )
        with self._lock:
            if (stored := self.log.alert_json(key)) is not None:
                return Alert.model_validate_json(stored)  # already sent: never twice

            contact = self._contact(watch.contact_ref)
            quiet = in_quiet_hours(now, watch.quiet_hours)
            plan = plan_channels(
                "campsite_opening", quiet, bool(contact.phone), bool(contact.email)
            )
            if not plan:
                if quiet:
                    # Held on purpose. Only this case starts with "alert held": the
                    # Orchestrator tells the user "quiet hours" when it sees that prefix.
                    raise NotifyFailed(
                        "alert held: quiet hours and no email address for this contact"
                    )
                raise NotifyFailed("this contact has no phone or email")

            link = booking_link(opening.campsite_id, opening.campground_id)
            body = f"{self.writer.write(opening, watch.nickname)} Book: {link}"
            subject = (
                f"Campsite open: {campground_name(opening)} site {opening.site_name}, "
                f"{dates_short(opening.start_date, opening.end_date)}"
            )
            alert_id = _alert_id(key)
            reasons: list[str] = []
            for name in plan:
                try:
                    self._deliver(name, contact, body, subject)
                except ChannelError as err:
                    reasons.append(f"{name}: {err}")
                    self._record(key, name, "failed", now, watch.contact_ref,
                                 "campsite_opening", alert_id, error=str(err))  # fmt: skip
                    continue
                alert = Alert(
                    alert_id=alert_id,
                    kind="campsite_opening",
                    recipient_ref=watch.contact_ref,
                    channel=name,  # type: ignore[arg-type]
                    body=body,
                    link=link,
                    related_id=opening.opening_id,
                    idempotency_key=key,
                    created_at=now,
                    provenance=Provenance(source=SOURCE, fetched_at=now),
                )
                self._record(key, name, "sent", now, watch.contact_ref,
                             "campsite_opening", alert_id, alert_json=alert.model_dump_json())  # fmt: skip
                return alert
            raise NotifyFailed(
                "no channel could send the alert (" + "; ".join(reasons) + ")"
            )

    # ---- safety messages (Check-in Monitor port) -------------------------------------
    def send(self, message: Any) -> None:
        """`message` has kind, recipient_ref, body, related_id, idempotency_key, created_at."""
        kind = message.kind
        if kind not in SAFETY_KINDS:
            raise ValueError(f"not a safety message kind: {kind}")
        key, ref = message.idempotency_key, message.recipient_ref
        with self._lock:
            contact = self._contact(ref)
            # Quiet hours are NOT looked at here, on purpose.
            plan = plan_channels(kind, False, bool(contact.phone), bool(contact.email))
            if not plan:
                raise NotifyFailed("this contact has no phone or email")
            alert_id = _alert_id(key)
            reasons: list[str] = []
            for name in plan:
                if self.log.was_sent(key, name):
                    continue  # this channel already delivered it
                try:
                    self._deliver(name, contact, message.body, SAFETY_SUBJECTS[kind])
                except ChannelError as err:
                    reasons.append(f"{name}: {err}")
                    self._record(key, name, "failed", message.created_at, ref, kind,
                                 alert_id, error=str(err))  # fmt: skip
                else:
                    self._record(
                        key, name, "sent", message.created_at, ref, kind, alert_id
                    )
            if not self.log.any_sent(key):
                raise NotifyFailed(
                    f"the {kind} message reached nobody for {ref} ("
                    + "; ".join(reasons)
                    + ")"
                )

    # ---- history, deletion -----------------------------------------------------------
    def history(self, recipient_ref: str) -> list[HistoryRow]:
        """What was sent to this contact, newest first (for GET /trips/{id}/alerts)."""
        return self.log.history(recipient_ref)

    def forget(self, recipient_ref: str) -> int:
        """Delete everything the log knows about this contact (after the trip)."""
        return self.log.forget(recipient_ref)

    # ---- helpers ---------------------------------------------------------------------
    def _contact(self, ref: str) -> Contact:
        contact = self.directory.lookup(ref)
        if contact is None:
            raise NotifyFailed(f"no contact found for {ref!r}")
        return contact

    def _deliver(self, name: str, contact: Contact, text: str, subject: str) -> str:
        channel = self.channels.get(name)
        if channel is None:
            raise ChannelError(f"the {name} channel is not set up")
        to = contact.phone if name == "sms" else contact.email
        if not to:
            raise ChannelError(f"this contact has no {name} address")
        return channel.send(to, text, subject if name == "email" else None)

    def _record(self, key, channel, status, when, ref, kind, alert_id, **extra) -> None:
        self.log.record(key, channel, status, when, recipient_ref=ref, kind=kind,
                        alert_id=alert_id, **extra)  # fmt: skip
