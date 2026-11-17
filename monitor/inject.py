"""A synthetic cancellation for the demo and the speed test: copy a snapshot and free some nights
of one site. The copy is labelled `synthetic`. It refuses to invent anything: the site and every
night must already be in the snapshot, and the nights must really be taken."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta

from .snapshot import Snapshot


class InjectionError(ValueError):
    """The requested cancellation does not make sense for this snapshot."""


def inject_cancellation(
    base: Snapshot, campsite_id: str, start: date, end: date, taken_at: datetime
) -> Snapshot:
    """Nights [start, end) of `campsite_id` become available, as of `taken_at`."""
    if end <= start:
        raise InjectionError("the end must be after the start")
    if taken_at <= base.taken_at:
        raise InjectionError("taken_at must be after the snapshot it is made from")
    target = next((s for s in base.month.sites if s.campsite_id == campsite_id), None)
    if target is None:
        raise InjectionError(f"campsite {campsite_id} is not in this snapshot")

    freed = dict(target.nights)
    night = start
    while night < end:
        if night not in freed:
            raise InjectionError(f"night {night.isoformat()} is not in the snapshot")
        if freed[night] == "available":
            raise InjectionError(
                f"night {night.isoformat()} is already available, so this is not a cancellation"
            )
        freed[night] = "available"
        night += timedelta(days=1)

    sites = tuple(
        replace(site, nights=freed) if site is target else site
        for site in base.month.sites
    )
    return Snapshot(
        taken_at=taken_at,
        origin="synthetic",
        source=f"synthetic cancellation injected into: {base.source}",
        month=replace(base.month, sites=sites),
    )
