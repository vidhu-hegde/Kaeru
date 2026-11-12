"""SafetyResult: pass/flag from fixed safety rules. Written by the Safety agent, read by Reviewer."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from .base import ContractModel, NonEmptyStr, Part


class RuleResult(Part):
    rule_id: NonEmptyStr
    passed: bool
    # The numbers the rule used (computed by code, never by an LLM).
    values: dict[str, float | int | str] = Field(default_factory=dict)


class SafetyResult(ContractModel):
    trip_id: NonEmptyStr
    plan_revision: int = Field(ge=1)  # which HikePlan.revision was checked
    status: Literal["pass", "flag"]
    rule_results: tuple[RuleResult, ...]
    # The ONLY LLM-written field: a plain-words explanation of a flag. Never decides pass/flag.
    explanation: str | None = None

    @model_validator(mode="after")
    def _status_follows_rules(self) -> SafetyResult:
        all_passed = all(r.passed for r in self.rule_results)
        if (self.status == "pass") != all_passed:
            raise ValueError("status must be 'pass' exactly when every rule passed")
        return self
