"""Alert: one message sent to one person on one channel. Written by the Notifier."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, model_validator

from .base import ContractModel, NonEmptyStr


class Alert(ContractModel):
    alert_id: NonEmptyStr
    kind: Literal["campsite_opening", "late_hiker"]
    recipient_ref: NonEmptyStr  # an ID; the real phone/email is looked up at send time
    channel: Literal["sms", "email", "console"]
    body: NonEmptyStr
    link: str | None = None  # built by code from IDs, never by an LLM
    related_id: NonEmptyStr  # opening_id or check-in reference
    idempotency_key: NonEmptyStr  # the same key is never sent twice
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _campsite_alert_has_secure_link(self) -> Alert:
        if self.kind == "campsite_opening" and not (self.link or "").startswith(
            "https://"
        ):
            raise ValueError("a campsite_opening alert needs an https:// booking link")
        return self
