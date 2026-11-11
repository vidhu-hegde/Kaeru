"""Conditions: weather and daylight for one park and day. Written by the weather tool."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .base import ContractModel


class Conditions(ContractModel):
    park_code: Literal["yose", "acad"]
    date: date
    temp_high_f: float
    temp_low_f: float
    precip_chance_pct: int = Field(ge=0, le=100)
    wind_mph: float = Field(ge=0)
    nws_alerts: tuple[str, ...] = ()
    sunrise: AwareDatetime
    sunset: AwareDatetime
    daylight_minutes: int = Field(ge=0)

    @model_validator(mode="after")
    def _consistent(self) -> Conditions:
        if self.temp_low_f > self.temp_high_f:
            raise ValueError("temp_low_f is above temp_high_f")
        if self.sunset <= self.sunrise:
            raise ValueError("sunset must be after sunrise")
        expected = int((self.sunset - self.sunrise).total_seconds() // 60)
        if abs(self.daylight_minutes - expected) > 1:
            raise ValueError("daylight_minutes does not match sunrise and sunset")
        return self
