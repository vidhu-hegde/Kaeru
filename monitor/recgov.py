"""Recreation.gov availability: how to ask. (Parsing the answer is added once we have seen it.)

The endpoint is not an official API and has no published terms for automated use; see
docs/decisions/0001-availability-source.md.
"""

from __future__ import annotations

from datetime import date

from schemas.base import CAMPGROUND_NAMES

BASE_URL = "https://www.recreation.gov/api/camps/availability/campground"


def month_start(day: date) -> date:
    return day.replace(day=1)


def availability_request(campground_id: int, month: date) -> tuple[str, dict[str, str]]:
    """The URL and query for one campground and one month (the answer covers every campsite)."""
    if campground_id not in CAMPGROUND_NAMES:
        raise ValueError(f"not one of our campgrounds: {campground_id}")
    first = month_start(month)
    return (
        f"{BASE_URL}/{campground_id}/month",
        {"start_date": f"{first.isoformat()}T00:00:00.000Z"},
    )
