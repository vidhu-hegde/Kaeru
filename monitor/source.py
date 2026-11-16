"""Where the Monitor gets availability from: a port, and the replay adapter.

There is deliberately no live adapter. Recreation.gov's robots.txt disallows /api for automated
clients, so the team decided (docs/decisions/006-availability-source.md) to replay saved answers
instead of polling. A live adapter can be added behind this same interface if Recreation.gov
approves low-rate reads.
"""

from __future__ import annotations

from datetime import date
from typing import Protocol, runtime_checkable

from .clock import Clock
from .errors import SourceUnavailable
from .recgov_parser import CampgroundMonth
from .repository import SnapshotRepository
from .snapshot import Snapshot


@runtime_checkable
class AvailabilitySource(Protocol):
    def fetch_snapshot(self, campground_id: int, month: date) -> Snapshot:
        """The answer for one campground-month, with when it was taken and whether it is real."""
        ...

    def fetch_month(self, campground_id: int, month: date) -> CampgroundMonth: ...


class ReplaySource:
    """Answers from saved snapshots. The clock says which one is "now": the newest snapshot taken
    at or before the clock's time. It never invents an answer and never touches the network."""

    def __init__(self, repository: SnapshotRepository, clock: Clock) -> None:
        self._repository = repository
        self._clock = clock

    def fetch_snapshot(self, campground_id: int, month: date) -> Snapshot:
        now = self._clock.now()
        snapshot = self._repository.latest(campground_id, month.replace(day=1), at=now)
        if snapshot is None:
            raise SourceUnavailable(
                f"no saved answer for campground {campground_id}, {month:%Y-%m}, at {now.isoformat()}"
            )
        return snapshot

    def fetch_month(self, campground_id: int, month: date) -> CampgroundMonth:
        return self.fetch_snapshot(campground_id, month).month
