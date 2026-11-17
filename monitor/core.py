"""The pure rules of the Monitor: no clock, no files, no network. Easy to test exactly.

An *opening* is a run of consecutive free nights at one site, cut to the watch's dates, at least
`min_nights` long. The run is the unit we alert on: a site free for nights 20 and 21 is one
opening (arrive 20, leave 22), not two.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta

from schemas.watch import WatchFilters

from .campsites import CampsiteInfo


def runs(nights: Iterable[date]) -> list[tuple[date, date]]:
    """Maximal runs of consecutive nights as (arrival, departure day), oldest first."""
    ordered = sorted(set(nights))
    found: list[tuple[date, date]] = []
    for night in ordered:
        if found and found[-1][1] == night:
            found[-1] = (found[-1][0], night + timedelta(days=1))
        else:
            found.append((night, night + timedelta(days=1)))
    return found


def dedupe_key(watch_id: str, campsite_id: str, start: date, end: date) -> str:
    """The opening_id: one watch, one site, one set of dates."""
    return f"{watch_id}|{campsite_id}|{start.isoformat()}|{end.isoformat()}"


def candidate_runs(
    free_nights: Mapping[str, set[date]], start: date, end: date, min_nights: int
) -> list[tuple[str, date, date]]:
    """(campsite_id, arrival, departure) for every long-enough run inside [start, end).

    Nights before `start` or on/after `end` are not the watch's nights, so they are dropped
    first and the run is cut there. Sorted by site, then date.
    """
    found = []
    for campsite_id in sorted(free_nights):
        inside = {n for n in free_nights[campsite_id] if start <= n < end}
        for arrival, departure in runs(inside):
            if (departure - arrival).days >= min_nights:
                found.append((campsite_id, arrival, departure))
    return found


def site_ok(filters: WatchFilters, site: CampsiteInfo) -> bool:
    """Does this site satisfy every filter the watch set? A filter on something we do not know
    about the site never matches: better to miss a site than to say it fits when we cannot tell."""
    if filters.site_types and site.site_type not in filters.site_types:
        return False
    if filters.loops and site.loop not in filters.loops:
        return False
    if filters.min_people is not None and (
        site.max_people is None or site.max_people < filters.min_people
    ):
        return False
    if filters.accessible is not None and site.accessible != filters.accessible:
        return False
    if filters.equipment and not set(filters.equipment) & set(site.equipment):
        return False
    return not (
        filters.vehicle_length_ft is not None
        and (
            site.max_vehicle_length_ft is None
            or site.max_vehicle_length_ft < filters.vehicle_length_ft
        )
    )
