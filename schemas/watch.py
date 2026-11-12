"""Watch: "tell me when a campsite matching this opens up". Written by the app, read by the Monitor."""

from __future__ import annotations

from datetime import date, time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field, field_validator, model_validator

from .base import CampgroundId, ContractModel, NonEmptyStr, Part


class WatchFilters(Part):
    """Optional narrowing. Empty/None means 'any'."""

    site_types: tuple[str, ...] = ()
    min_people: int | None = Field(default=None, ge=1)
    accessible: bool | None = None
    loops: tuple[str, ...] = ()
    # Compared exactly as written in data/clean/campsites.csv (including its odd spellings).
    # A site matches when its allowed equipment includes ANY of these.
    equipment: tuple[NonEmptyStr, ...] = ()
    # Longest vehicle/trailer in feet; a site matches only if its max length is at least this.
    # None = do not filter on length.
    vehicle_length_ft: int | None = Field(default=None, ge=1)


class QuietHours(Part):
    """Hours when campsite alerts must not wake the user. Can wrap midnight (22:00 -> 07:00)."""

    start: time
    end: time
    timezone: NonEmptyStr  # IANA name, e.g. "America/Los_Angeles"

    @field_validator("timezone")
    @classmethod
    def _known_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as err:
            raise ValueError(f"unknown timezone: {value}") from err
        return value

    @model_validator(mode="after")
    def _not_empty_or_full_day(self) -> QuietHours:
        if self.start == self.end:
            raise ValueError("quiet hours start and end must differ")
        return self


class Watch(ContractModel):
    watch_id: NonEmptyStr
    trip_id: NonEmptyStr | None = (
        None  # set when the user starts a trip from this watch
    )
    nickname: NonEmptyStr  # the only watch detail the Notifier's LLM may see
    campground_ids: tuple[CampgroundId, ...] = Field(min_length=1)
    start_date: date  # first night wanted
    end_date: date  # departure day, so nights = end_date - start_date
    min_nights: int = Field(ge=1)
    filters: WatchFilters = WatchFilters()
    contact_ref: NonEmptyStr  # an ID only; phone/email are looked up by the Notifier
    quiet_hours: QuietHours | None = None
    active: bool = True

    @model_validator(mode="after")
    def _dates_make_sense(self) -> Watch:
        span = (self.end_date - self.start_date).days
        if span < 1:
            raise ValueError("end_date must be after start_date")
        if self.min_nights > span:
            raise ValueError("min_nights is longer than the date range")
        return self
