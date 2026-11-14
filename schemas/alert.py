"""Alert: one message sent to one person on one channel. Written by the Notifier."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, model_validator

from .base import ContractModel, NonEmptyStr

# Kinds that are about someone's safety. They are never held back by quiet hours (CLAUDE.md);
# only a campsite_opening can be.
SAFETY_KINDS = frozenset(
    {"late_hiker", "checkin_reminder", "all_clear", "off_route_warning"}
)


class Alert(ContractModel):
    alert_id: NonEmptyStr
    kind: Literal[
        "campsite_opening",
        "late_hiker",
        "checkin_reminder",
        "all_clear",
        "off_route_warning",
    ]
    recipient_ref: NonEmptyStr  # an ID; the real phone/email is looked up at send time
    channel: Literal["sms", "email", "console"]
    body: NonEmptyStr
    link: str | None = None  # built by code from IDs, never by an LLM
    related_id: NonEmptyStr  # opening_id or check-in reference
    idempotency_key: NonEmptyStr  # the same key is never sent twice
    created_at: AwareDatetime

    @property
    def bypasses_quiet_hours(self) -> bool:
        """True for every safety kind; only campsite alerts wait out quiet hours."""
        return self.kind in SAFETY_KINDS

    @model_validator(mode="after")
    def _campsite_alert_has_secure_link(self) -> Alert:
        if self.kind == "campsite_opening" and not (self.link or "").startswith(
            "https://"
        ):
            raise ValueError("a campsite_opening alert needs an https:// booking link")
        return self
