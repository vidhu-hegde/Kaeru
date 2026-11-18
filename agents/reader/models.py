"""What the model (or the backup rules) answers: a value and a quote for each field."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Read(BaseModel):
    """One field: what the email says, and the email text it says it in."""

    value: str | int | None = None
    quote: str | None = None


class Extraction(BaseModel):
    kind: Literal["booking", "cancellation", "not_a_booking"]
    reservation_count: int = Field(default=1, ge=0)
    campground: Read = Read()
    confirmation_no: Read = Read()
    site_name: Read = Read()
    arrival_date: Read = Read()
    departure_date: Read = Read()
    party_size: Read = Read()
