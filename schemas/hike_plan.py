"""HikePlan: 1-3 hikes per day. Written by the Planner; every number comes from tools, not the LLM."""

from __future__ import annotations

from datetime import date

from pydantic import AwareDatetime, Field, model_validator

from .base import ContractModel, NonEmptyStr, Part, Provenance, TrailId


class Hike(Part):
    trail_id: TrailId
    name: NonEmptyStr
    distance_miles: float = Field(gt=0)
    elevation_gain_ft: float = Field(ge=0)
    est_duration_minutes: int = Field(gt=0)
    start_time: AwareDatetime
    turnaround_time: AwareDatetime | None = None
    expected_return: AwareDatetime
    # Provenance of the NUMBERS above: must name the tool that computed them.
    provenance: Provenance

    @model_validator(mode="after")
    def _times_in_order(self) -> Hike:
        if self.expected_return <= self.start_time:
            raise ValueError("expected_return must be after start_time")
        if self.turnaround_time is not None and not (
            self.start_time < self.turnaround_time <= self.expected_return
        ):
            raise ValueError("turnaround_time must be between start and return")
        return self


class HikeDay(Part):
    date: date
    hikes: tuple[Hike, ...] = Field(min_length=1, max_length=3)
    # What to pack for this day, in plain words. Made by code from the Ten Essentials and the
    # day's weather and trails (no LLM, no amounts). Empty = not made yet.
    gear: tuple[NonEmptyStr, ...] = Field(default=(), max_length=40)


class HikePlan(ContractModel):
    trip_id: NonEmptyStr
    # 1 for the first plan; +1 each time the Reviewer sends it back and the Planner revises it.
    revision: int = Field(ge=1)
    days: tuple[HikeDay, ...] = Field(min_length=1)
