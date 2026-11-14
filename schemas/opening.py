"""Opening: a campsite that just became free and matches a Watch. Written by the Monitor."""

from __future__ import annotations

from datetime import date

from pydantic import AwareDatetime, Field, model_validator

from .base import CampgroundId, ContractModel, NonEmptyStr


class Opening(ContractModel):
    opening_id: NonEmptyStr  # = the dedupe key: (watch, campsite, start, end)
    watch_id: NonEmptyStr
    campground_id: CampgroundId
    # Recreation.gov campsite ID, used to build the booking link.
    campsite_id: NonEmptyStr
    site_name: NonEmptyStr
    loop: str | None = None
    site_type: str | None = None
    start_date: date  # arrival
    end_date: date  # departure day
    nights: int = Field(ge=1)
    # Set once when the opening appears; the same for every poll while it stays open. A reopening
    # after the site was taken gets a new value. The OpeningFound event id uses it (docs/contracts.md).
    first_seen_at: AwareDatetime
    # No link field on purpose: booking links are built by code (notifier/links.py), never stored.

    @model_validator(mode="after")
    def _nights_match_dates(self) -> Opening:
        span = (self.end_date - self.start_date).days
        if span < 1:
            raise ValueError("end_date must be after start_date")
        if self.nights != span:
            raise ValueError("nights does not match start_date and end_date")
        return self
