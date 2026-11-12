"""Contact: how to reach a person. Written by Intake, read only by the Notifier and Check-in Monitor.

A Watch holds only the `contact_id` (`Watch.contact_ref`), never the phone or email itself.
Phone numbers are US mobile numbers in E.164 form (+12075551234); other countries are not
supported in v1.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import StringConstraints, model_validator

from .base import ContractModel, NonEmptyStr

UsPhone = Annotated[str, StringConstraints(pattern=r"^\+1[2-9]\d{9}$")]
Email = Annotated[
    str,
    StringConstraints(
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", strip_whitespace=True, max_length=254
    ),
]
Relationship = Literal[
    "parent", "partner", "sibling", "other_family", "friend", "other"
]


class Contact(ContractModel):
    contact_id: NonEmptyStr
    user_id: NonEmptyStr  # whose contact this is
    role: Literal[
        "self", "emergency"
    ]  # "self" gets campsite alerts; "emergency" gets late-hiker alerts
    name: NonEmptyStr
    relationship: Relationship | None = None  # only for emergency contacts
    phone: UsPhone | None = None
    email: Email | None = None
    informed: bool = False  # has the user told them they are an emergency contact?

    @model_validator(mode="after")
    def _reachable(self) -> Contact:
        if self.phone is None and self.email is None:
            raise ValueError("a contact needs a phone number or an email")
        return self
