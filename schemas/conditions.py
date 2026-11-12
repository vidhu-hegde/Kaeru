"""Conditions: weather, daylight and closures for one park and day. Written by the Conditions agent.

Every value carries its own source and time (CLAUDE.md), because one record mixes values from
different places and fetch times (NWS forecast, sun times calculated by code, NPS alerts).
The values stay plain fields (`conditions.temp_high_f`); `field_provenance` says where each came from.

The NWS forecast only reaches about 7 days ahead. For a later date, `forecast_available` is False,
the four weather values are None, and the Planner/Safety can say "no forecast yet" instead of failing.
Sun times can always be calculated, so they are always present.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, Field, model_validator

from .base import CampgroundId, ContractModel, NonEmptyStr, Part, Provenance, TrailId

# Values that need a source in `field_provenance`.
WEATHER_FIELDS = (
    "temp_high_f",
    "temp_low_f",
    "precip_chance_pct",
    "wind_mph",
)  # only with a forecast
ALWAYS_FIELDS = ("nws_alerts", "sunrise", "sunset", "daylight_minutes")
VALUE_FIELDS = WEATHER_FIELDS + ALWAYS_FIELDS


class Closure(Part):
    """Something closed: a campground, road or trail (e.g. from NPS alerts or campground dates)."""

    kind: Literal["campground", "road", "trail", "other"]
    name: NonEmptyStr
    status: NonEmptyStr  # e.g. "Closed for rockfall repair"
    campground_id: CampgroundId | None = (
        None  # lets Safety and the Monitor match by code
    )
    trail_id: TrailId | None = None  # lets Safety match a closure to a hike
    starts_on: date | None = None  # NPS alerts have no dates, so these are often None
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
    forecast_available: bool  # False when the date is beyond the NWS forecast range
    temp_high_f: float | None = None
    temp_low_f: float | None = None
    precip_chance_pct: int | None = Field(default=None, ge=0, le=100)
    wind_mph: float | None = Field(default=None, ge=0)
    nws_alerts: tuple[str, ...] = ()
    sunrise: AwareDatetime
    sunset: AwareDatetime
    daylight_minutes: int = Field(ge=0)
    # One source + time for EVERY value present: the ALWAYS_FIELDS, plus the WEATHER_FIELDS
    # when forecast_available is True.
    field_provenance: dict[str, Provenance]
    closures: tuple[Closure, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Conditions:
        if self.sunset <= self.sunrise:
            raise ValueError("sunset must be after sunrise")
        expected = int((self.sunset - self.sunrise).total_seconds() // 60)
        if abs(self.daylight_minutes - expected) > 1:
            raise ValueError("daylight_minutes does not match sunrise and sunset")

        weather = {name: getattr(self, name) for name in WEATHER_FIELDS}
        if self.forecast_available:
            if absent := [name for name, value in weather.items() if value is None]:
                raise ValueError(f"forecast_available is True but missing: {absent}")
            if self.temp_low_f > self.temp_high_f:
                raise ValueError("temp_low_f is above temp_high_f")
            required = set(VALUE_FIELDS)
        else:
            if present := [
                name for name, value in weather.items() if value is not None
            ]:
                raise ValueError(
                    f"forecast_available is False but weather is set: {present}"
                )
            required = set(ALWAYS_FIELDS)

        given = set(self.field_provenance)
        if missing := required - given:
            raise ValueError(f"field_provenance is missing: {sorted(missing)}")
        if unknown := given - required:
            raise ValueError(
                f"field_provenance has entries for absent values: {sorted(unknown)}"
            )
        return self
