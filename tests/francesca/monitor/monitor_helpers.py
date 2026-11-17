"""Builders and a scripted availability source for the Monitor tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from monitor.campsites import CampsiteInfo
from monitor.errors import AvailabilityBlocked, SourceUnavailable
from monitor.recgov_parser import CampgroundMonth, SiteMonth
from monitor.snapshot import Snapshot
from schemas import Provenance, Watch
from schemas.watch import WatchFilters

UTC = timezone.utc  # noqa: UP017
T0 = datetime(2026, 11, 14, 12, 0, tzinfo=UTC)
NOV = date(2026, 11, 1)
DEC = date(2026, 12, 1)
UPPER_PINES = 232447


def nov(day: int) -> date:
    return date(2026, 11, day)


def nights(
    avail: tuple[int, ...] = (), days: range = range(15, 31), month: int = 11
) -> dict[date, str]:
    """Nights of one month: `avail` days are free, the rest of `days` are reserved."""
    return {
        date(2026, month, d): "available" if d in avail else "reserved" for d in days
    }


def site(
    campsite_id: str,
    node: dict[date, str],
    name: str | None = None,
    loop: str = "Upper Pines",
    site_type: str = "STANDARD NONELECTRIC",
) -> SiteMonth:
    return SiteMonth(
        campsite_id=campsite_id,
        site=name or f"S{campsite_id}",
        loop=loop,
        site_type=site_type,
        nights=node,  # type: ignore[arg-type]
    )


def info(campsite_id: str, **overrides) -> CampsiteInfo:
    base = {
        "campsite_id": campsite_id,
        "campground_id": UPPER_PINES,
        "site_name": f"S{campsite_id}",
        "loop": "Upper Pines",
        "site_type": "STANDARD NONELECTRIC",
        "accessible": False,
        "max_people": 6,
        "min_people": None,
        "max_vehicle_length_ft": 27,
        "equipment": ("SMALL TENT", "Trailer"),
    }
    base.update(overrides)
    return CampsiteInfo(**base)  # type: ignore[arg-type]


def make_watch(**overrides) -> Watch:
    base = {
        "watch_id": "w1",
        "nickname": "test watch",
        "campground_ids": (UPPER_PINES,),
        "start_date": nov(20),
        "end_date": nov(25),
        "min_nights": 2,
        "contact_ref": "user-1",
        "provenance": Provenance(source="test", fetched_at=T0),
    }
    base.update(overrides)
    if isinstance(base.get("filters"), dict):
        base["filters"] = WatchFilters(**base["filters"])
    return Watch(**base)  # type: ignore[arg-type]


class FakeSource:
    """Answers from a dict, and can be told to fail. Records what was asked."""

    def __init__(self) -> None:
        self.snapshots: dict[tuple[int, date], Snapshot] = {}
        self.down: set[tuple[int, date]] = set()
        self.blocked = False
        self.asked: list[tuple[int, date]] = []

    def put(
        self,
        sites: list[SiteMonth],
        campground_id: int = UPPER_PINES,
        month: date = NOV,
        taken_at: datetime = T0,
        origin: str = "real",
    ) -> None:
        self.snapshots[(campground_id, month)] = Snapshot(
            taken_at=taken_at,
            origin=origin,  # type: ignore[arg-type]
            source="fake source",
            month=CampgroundMonth(campground_id, month, tuple(sites)),
        )

    def fetch_snapshot(self, campground_id: int, month: date) -> Snapshot:
        key = (campground_id, month.replace(day=1))
        self.asked.append(key)
        if self.blocked:
            raise AvailabilityBlocked("blocked", retry_after_seconds=600)
        if key in self.down or key not in self.snapshots:
            raise SourceUnavailable(f"no answer for {key}")
        return self.snapshots[key]

    def fetch_month(self, campground_id: int, month: date) -> CampgroundMonth:
        return self.fetch_snapshot(campground_id, month).month


def minutes(n: float) -> timedelta:
    return timedelta(minutes=n)


def make_snapshot_of(
    sites: list[SiteMonth],
    campground_id: int = UPPER_PINES,
    month: date = NOV,
    taken_at: datetime = T0,
    origin: str = "real",
) -> Snapshot:
    return Snapshot(
        taken_at=taken_at,
        origin=origin,  # type: ignore[arg-type]
        source="fake source",
        month=CampgroundMonth(campground_id, month, tuple(sites)),
    )
