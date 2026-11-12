"""UserProfile: what the Planner and Safety need to know about the hiker. Written by Intake.

Kept apart from Contact on purpose: the Planner and Safety read the profile and never see phone
numbers or emails (each agent sees only what it needs).
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from .base import ContractModel, NonEmptyStr

Experience = Literal["rarely", "few_times_a_year", "monthly", "weekly"]
FitnessLevel = Literal["beginner", "moderate", "good", "very_good"]


class UserProfile(ContractModel):
    user_id: NonEmptyStr
    display_name: NonEmptyStr
    experience: Experience  # how often they hike
    fitness_level: FitnessLevel
    recent_longest_miles: float | None = Field(
        default=None, ge=0
    )  # None = no hike lately
    recent_climb_ft: int | None = Field(default=None, ge=0)  # None = not sure / no hike
