"""Turn a Recreation.gov "month" answer into plain objects the Monitor can compare.

Format as seen on 2026-11-13 (docs/decisions/006-availability-source.md):
  {"campsites": {"<campsite_id>": {"site": "044", "loop": ..., "campsite_type": ...,
                                  "availabilities": {"2026-11-17T00:00:00Z": "Available", ...}}},
   "count": N}

Safety rule: only the exact status "Available" counts as free. A status we have never seen
becomes "unknown", and a closed campground (empty `availabilities`) has no nights at all.
Nothing is ever treated as available by default.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from .errors import SourceError

NightStatus = Literal[
    "available", "reserved", "closed", "not_reservable", "not_available", "unknown"
]

_STATUS: dict[str, NightStatus] = {
    "Available": "available",
    "Reserved": "reserved",
    "Closed": "closed",
    "Not Reservable": "not_reservable",
    "Not Available": "not_available",
}


class UnexpectedFormat(SourceError):
    """The answer is not the month format we know (a block page, an error, a change)."""


@dataclass(frozen=True)
class SiteMonth:
    campsite_id: str
    site: str
    loop: str
    site_type: str
    nights: Mapping[date, NightStatus]  # empty when the campground has no data (closed)

    def available_nights(self) -> list[date]:
        return sorted(n for n, status in self.nights.items() if status == "available")


@dataclass(frozen=True)
class CampgroundMonth:
    campground_id: int
    month: date  # first day of the month asked for
    sites: tuple[SiteMonth, ...]

    @property
    def has_data(self) -> bool:
        """False for a closed campground: its sites are listed but have no nights."""
        return any(site.nights for site in self.sites)


def parse_month(body: bytes, campground_id: int, month: date) -> CampgroundMonth:
    import json

    try:
        data: Any = json.loads(body)
    except ValueError as err:
        raise UnexpectedFormat("the answer is not JSON") from err
    if not isinstance(data, dict) or not isinstance(data.get("campsites"), dict):
        raise UnexpectedFormat("the answer has no 'campsites' map")
    sites = []
    for key, raw in data["campsites"].items():
        if not isinstance(raw, dict):
            raise UnexpectedFormat(f"campsite {key} is not an object")
        availabilities = raw.get("availabilities") or {}
        if not isinstance(availabilities, dict):
            raise UnexpectedFormat(f"campsite {key} has bad availabilities")
        try:
            nights = {
                date.fromisoformat(night[:10]): _STATUS.get(str(status), "unknown")
                for night, status in availabilities.items()
            }
        except ValueError as err:
            raise UnexpectedFormat(f"campsite {key} has a bad night date") from err
        sites.append(
            SiteMonth(
                campsite_id=str(raw.get("campsite_id", key)),
                site=str(raw.get("site", "")),
                loop=str(raw.get("loop", "")),
                site_type=str(raw.get("campsite_type", "")),
                nights=nights,
            )
        )
    return CampgroundMonth(campground_id, month.replace(day=1), tuple(sites))
