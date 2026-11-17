"""Escalations: when the app stops and asks the user instead of guessing (CLAUDE.md).

Each reason has a plain-words message and the statuses the trip may move to once the user
has decided. The late-hiker alert is NOT an escalation: it never waits for the user.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum

from .models import Escalation
from .status import TripStatus

S = TripStatus


class EscalationReason(StrEnum):
    REVIEW_EXHAUSTED = "review_exhausted"  # the Reviewer sent the plan back 3 times
    SAFETY_UNRESOLVED = "safety_unresolved"  # safety kept flagging the plan
    STALE_DATA = "stale_data"  # a source is down or the data is too old
    FIELD_INVALID = (
        "field_invalid"  # a booking-email field is missing or failed validation
    )
    AVAILABILITY_BLOCKED = "availability_blocked"  # Recreation.gov is rate-limiting us
    LOOP_GUARD = "loop_guard"  # agents kept passing work back and forth
    AGENT_ERROR = "agent_error"  # an agent broke its contract or crashed
    NO_SAFE_HIKES = "no_safe_hikes"  # the Planner found no hike that passes Safety
    NOTIFY_FAILED = (
        "notify_failed"  # an opening was found but the alert could not be sent
    )


def _entry(text: str, *resume_to: TripStatus) -> tuple[str, tuple[TripStatus, ...]]:
    return text, resume_to


_TEXT: dict[EscalationReason, tuple[str, tuple[TripStatus, ...]]] = {
    EscalationReason.REVIEW_EXHAUSTED: _entry(
        (
            "We tried three times to fix your plan but a few problems are still left. "
            "Please look at them before you go, or change your trip details and try again."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.SAFETY_UNRESOLVED: _entry(
        (
            "Our safety checks keep flagging this plan and we could not find a safe version. "
            "Try a different day or an easier hike."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.STALE_DATA: _entry(
        (
            "We could not get up-to-date weather or park information, so we paused "
            "planning instead of guessing. If your trip is still months away, there may be "
            "no forecast for your dates yet; we will check your plan again about a week "
            "before you go. Otherwise, please try again a little later."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.FIELD_INVALID: _entry(
        (
            "We could not read some of your booking details with confidence. Please check "
            "them or paste the email again."
        ),
        S.READING_EMAIL,
        S.AWAITING_CONFIRMATION,
        S.CANCELLED,
    ),
    EscalationReason.AVAILABILITY_BLOCKED: _entry(
        (
            "Recreation.gov is slowing us down, so we paused your campsite watch to stay "
            "polite. We will tell you when it is safe to resume."
        ),
        S.WATCHING,
        S.CANCELLED,
    ),
    EscalationReason.LOOP_GUARD: _entry(
        (
            "Two parts of the app kept passing your plan back and forth, so we stopped it. "
            "Nothing was sent to anyone. Please try again or change your trip details."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.AGENT_ERROR: _entry(
        (
            "Something went wrong inside the app while working on your trip. "
            "Nothing was sent to anyone. Please try again."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.NO_SAFE_HIKES: _entry(
        (
            "We could not find a hike that is safe for your fitness and the conditions on "
            "these dates. Nothing was sent to anyone. Try other dates, or check back closer "
            "to the trip."
        ),
        S.PLANNING,
        S.CANCELLED,
    ),
    EscalationReason.NOTIFY_FAILED: _entry(
        (
            "We found a campsite opening but could not send you the alert. "
            "We will keep watching."
        ),
        S.WATCHING,
        S.CANCELLED,
    ),
}


def build_escalation(
    reason: EscalationReason,
    now: datetime,
    details: Mapping[str, str] | None = None,
    extra_message: str = "",
) -> Escalation:
    text, resume_to = _TEXT[reason]
    message = f"{text}\n\n{extra_message}".strip() if extra_message else text
    return Escalation(
        reason=reason.value,
        message=message,
        details=dict(details or {}),
        resume_to=resume_to,
        created_at=now,
    )
