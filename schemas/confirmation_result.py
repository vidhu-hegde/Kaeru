"""ConfirmationResult: what the Confirmation Reader found in a booking email.

A `Reservation` needs all six fields, but the Reader must also be able to say "I found only some
of them" or "this is not a booking". This is the Reader's answer. When status is `ok`, the
Orchestrator turns the fields into a `Reservation` (with `user_confirmed_fields` empty) and the
user confirms each field.

Rule (CLAUDE.md): never guess. A field the Reader is unsure about is left out and listed in
`missing`; every field that IS present must come with the email text it was read from.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import Field, model_validator

from .base import CampgroundId, ContractModel, NonEmptyStr, Part
from .reservation import CONFIRMABLE_FIELDS


class ConfirmedFields(Part):
    """The six Reservation fields; each is None when the Reader did not find it."""

    confirmation_no: NonEmptyStr | None = None
    campground_id: CampgroundId | None = None
    site_name: NonEmptyStr | None = None
    arrival_date: date | None = None
    departure_date: date | None = None
    party_size: int | None = Field(default=None, ge=1)

    def found(self) -> set[str]:
        return {name for name in CONFIRMABLE_FIELDS if getattr(self, name) is not None}


class ConfirmationResult(ContractModel):
    trip_id: NonEmptyStr  # created by Intake when the trip starts; the Reader reuses it
    status: Literal["ok", "ask_user", "not_a_reservation", "unsupported_campground"]
    fields: ConfirmedFields = ConfirmedFields()
    # Field name -> the exact email text it was read from. One entry per field found.
    source_text: dict[str, NonEmptyStr] = Field(default_factory=dict)
    missing: tuple[str, ...] = ()  # fields still needed
    message: NonEmptyStr  # plain words for the user

    @model_validator(mode="after")
    def _consistent(self) -> ConfirmationResult:
        found = self.fields.found()
        everything = set(CONFIRMABLE_FIELDS)

        if unknown := set(self.missing) - everything:
            raise ValueError(f"not a reservation field: {sorted(unknown)}")
        if len(set(self.missing)) != len(self.missing):
            raise ValueError("missing lists a field twice")
        if set(self.source_text) != found:
            raise ValueError(
                "source_text needs exactly one entry for each field found "
                f"(found {sorted(found)}, source_text has {sorted(self.source_text)})"
            )
        if (
            self.fields.arrival_date
            and self.fields.departure_date
            and self.fields.departure_date <= self.fields.arrival_date
        ):
            raise ValueError("departure_date must be after arrival_date")

        match self.status:
            case "ok":
                if found != everything or self.missing:
                    raise ValueError(
                        "status ok needs all six fields and nothing missing"
                    )
            case "ask_user":
                if set(self.missing) != everything - found or not self.missing:
                    raise ValueError(
                        "status ask_user: missing must list exactly the fields not found"
                    )
            case "not_a_reservation":
                if found or self.missing:
                    raise ValueError(
                        "status not_a_reservation has no fields and nothing missing"
                    )
            case "unsupported_campground":
                if "campground_id" in found:
                    raise ValueError(
                        "status unsupported_campground cannot have a campground_id"
                    )
        return self
