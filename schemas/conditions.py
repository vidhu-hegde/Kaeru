"""Conditions: weather, daylight and closures for one park and day. Written by the weather/closure tools.

Every value carries its own source and time (CLAUDE.md), because one record mixes values from
different places and fetch times (NWS forecast, sun times calculated by code, NPS alerts).
The values stay plain fields (`conditions.temp_high_f`); `field_provenance` says where each came from.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .base import ContractModel, NonEmptyStr, Part, Provenance

# The values that need a source in `field_provenance`. Keep in sync with the fields below.
VALUE_FIELDS = (
    "temp_high_f",
    "temp_low_f",
    "precip_chance_pct",
    "wind_mph",
    "nws_alerts",
    "sunrise",
    "sunset",
    "daylight_minutes",
)


class Closure(Part):
    """Something closed: a campground, road or trail (e.g. from NPS alerts)."""

    kind: Literal["campground", "road", "trail", "other"]
    name: NonEmptyStr
    status: NonEmptyStr  # e.g. "Closed for rockfall repair"
    trail_id: str | None = None  # lets Safety match a closure to a hike
    starts_on: date | None = None
    ends_on: date | None = None  # None = no end date announced
    provenance: Provenance

    @model_validator(mode="after")
    def _dates_in_order(self) -> Closure:
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValueError("closure ends_on is before starts_on")
        return self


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
    # One source + time for EVERY value above (exactly the names in VALUE_FIELDS).
    field_provenance: dict[str, Provenance]
    closures: tuple[Closure, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Conditions:
        if self.temp_low_f > self.temp_high_f:
            raise ValueError("temp_low_f is above temp_high_f")
        if self.sunset <= self.sunrise:
            raise ValueError("sunset must be after sunrise")
        expected = int((self.sunset - self.sunrise).total_seconds() // 60)
        if abs(self.daylight_minutes - expected) > 1:
            raise ValueError("daylight_minutes does not match sunrise and sunset")
        given = set(self.field_provenance)
        if missing := set(VALUE_FIELDS) - given:
            raise ValueError(f"field_provenance is missing: {sorted(missing)}")
        if unknown := given - set(VALUE_FIELDS):
            raise ValueError(f"field_provenance has unknown values: {sorted(unknown)}")
        return self
