"""Booking links, built by code from IDs (CLAUDE.md). An LLM never writes a link.

Recreation.gov documents no date parameters for its pages, so the link opens the exact campsite
and the dates are written in the message text. A campsite ID that is not plain digits (so it
cannot smuggle anything into a URL) falls back to the campground page.
"""

from __future__ import annotations

import re

BASE = "https://www.recreation.gov/camping"
_DIGITS = re.compile(r"[0-9]{1,12}")


def campground_link(campground_id: int) -> str:
    return f"{BASE}/campgrounds/{int(campground_id)}"


def booking_link(campsite_id: str, campground_id: int) -> str:
    if _DIGITS.fullmatch(campsite_id or ""):
        return f"{BASE}/campsites/{campsite_id}"
    return campground_link(campground_id)
