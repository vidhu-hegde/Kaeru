"""Which phone numbers can a Twilio TRIAL account text? Only the ones verified in its console.

`check_numbers` asks Twilio for the verified numbers (a read-only call) and compares. It sends
nothing. Adding a number is done by a person in the Twilio console (Verified Caller IDs).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class NumberCheck:
    verified: tuple[str, ...]
    not_verified: tuple[str, ...]


def normalize(number: str) -> str:
    """'(207) 555-0101' -> '+12075550101' (US numbers only, like the Contact format)."""
    digits = re.sub(r"\D", "", number)
    if len(digits) == 10:
        digits = "1" + digits
    return "+" + digits


def check_numbers(client: Any, numbers: Iterable[str]) -> NumberCheck:
    known = {normalize(c.phone_number) for c in client.outgoing_caller_ids.list()}
    wanted = [normalize(n) for n in numbers]
    return NumberCheck(
        tuple(n for n in wanted if n in known),
        tuple(n for n in wanted if n not in known),
    )
