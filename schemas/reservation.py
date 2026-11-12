"""Reservation: what we read from the user's booking email. Written by Intake, read by Planner."""

from __future__ import annotations

from datetime import date
from typing import ClassVar

from pydantic import Field, field_validator, model_validator

from .base import CampgroundId, ContractModel, NonEmptyStr

CONFIRMABLE_FIELDS = (
    "confirmation_no",
    "campground_id",
    "site_name",
    "arrival_date",
    "departure_date",
    "party_size",
)


class Reservation(ContractModel):
    CONFIRMABLE: ClassVar[tuple[str, ...]] = CONFIRMABLE_FIELDS

    trip_id: (
        NonEmptyStr  # ties the reservation to the plan, safety result and check-ins
    )
    confirmation_no: NonEmptyStr
    campground_id: CampgroundId
    site_name: NonEmptyStr
    arrival_date: date
    departure_date: date
    party_size: int = Field(ge=1)
    # Fields the USER has confirmed. Planning may start only when this is every field.
    user_confirmed_fields: tuple[str, ...] = ()

    @field_validator("user_confirmed_fields")
    @classmethod
    def _known_fields(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        unknown = set(value) - set(CONFIRMABLE_FIELDS)
        if unknown:
            raise ValueError(f"not a reservation field: {sorted(unknown)}")
        return value

    @model_validator(mode="after")
    def _dates_make_sense(self) -> Reservation:
        if self.departure_date <= self.arrival_date:
            raise ValueError("departure_date must be after arrival_date")
        return self

    @property
    def is_fully_confirmed(self) -> bool:
        return set(self.user_confirmed_fields) == set(CONFIRMABLE_FIELDS)
