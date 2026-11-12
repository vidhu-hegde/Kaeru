"""CheckIn: 'tell me when you are back from the hike'. Written by the Check-in timer."""

from __future__ import annotations

from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .base import ContractModel, NonEmptyStr


class CheckIn(ContractModel):
    trip_id: NonEmptyStr
    hike_ref: NonEmptyStr
    expected_return_at: AwareDatetime
    grace_minutes: int = Field(ge=0)
    status: Literal["pending", "checked_in", "overdue", "escalated"]
    checked_in_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def _time_matches_status(self) -> CheckIn:
        if (self.status == "checked_in") != (self.checked_in_at is not None):
            raise ValueError(
                "checked_in_at must be set exactly when status is 'checked_in'"
            )
        return self
