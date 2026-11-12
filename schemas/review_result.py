"""ReviewResult: the Reviewer's verdict on a plan. Written by the Reviewer, read by the Orchestrator.

The Orchestrator sends a plan back up to MAX_SEND_BACKS times. After that the verdict must be
"escalate" and the user is told what is unresolved (CLAUDE.md escalation rule).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .base import ContractModel, NonEmptyStr

MAX_SEND_BACKS = 3


class ReviewResult(ContractModel):
    trip_id: NonEmptyStr
    plan_revision: int = Field(ge=1)  # which HikePlan.revision was reviewed
    verdict: Literal["approved", "send_back", "escalate"]
    reason: NonEmptyStr | None = None  # required unless approved
    round_number: int = Field(ge=1)  # 1 = first review of this trip

    @model_validator(mode="after")
    def _verdict_rules(self) -> ReviewResult:
        if self.verdict != "approved" and self.reason is None:
            raise ValueError("a reason is required unless the plan is approved")
        if self.verdict == "send_back" and self.round_number > MAX_SEND_BACKS:
            raise ValueError(
                f"a plan can be sent back {MAX_SEND_BACKS} times; after that the verdict is 'escalate'"
            )
        return self
