"""Event: the envelope for agent-to-agent messages. The Orchestrator routes by `type`."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, model_validator

from .alert import Alert
from .base import ContractModel, NonEmptyStr
from .check_in import CheckIn
from .hike_plan import HikePlan
from .opening import Opening
from .reservation import Reservation
from .review_result import ReviewResult
from .safety_result import SafetyResult

# Which payload format each event type carries. Add a new type here + CHANGELOG + version bump.
EVENT_PAYLOADS: dict[str, type[ContractModel]] = {
    "OpeningFound": Opening,
    "CheckInOverdue": CheckIn,
    "AlertSent": Alert,
    "PlanProposed": HikePlan,
    "SafetyChecked": SafetyResult,
    "ReservationConfirmed": Reservation,
    "HikeStarted": CheckIn,
    "PlanReviewed": ReviewResult,
}


class Event(ContractModel):
    event_id: NonEmptyStr
    type: Literal[
        "OpeningFound",
        "CheckInOverdue",
        "AlertSent",
        "PlanProposed",
        "SafetyChecked",
        "ReservationConfirmed",
        "HikeStarted",
        "PlanReviewed",
    ]
    payload: (
        Opening | CheckIn | Alert | HikePlan | SafetyResult | Reservation | ReviewResult
    )
    # Ties together everything caused by one trigger (for tracing).
    correlation_id: NonEmptyStr
    producer: NonEmptyStr  # which agent/service made it
    created_at: AwareDatetime

    @model_validator(mode="after")
    def _payload_matches_type(self) -> Event:
        expected = EVENT_PAYLOADS[self.type]
        if not isinstance(self.payload, expected):
            # ValueError (not TypeError): pydantic only turns ValueError into a ValidationError.
            raise ValueError(  # noqa: TRY004
                f"event type {self.type} must carry a {expected.__name__}"
            )
        return self
