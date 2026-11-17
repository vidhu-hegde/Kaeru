"""Small builders for the snapshot tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from monitor.recgov_parser import CampgroundMonth, SiteMonth, parse_month
from monitor.snapshot import Snapshot

UTC = timezone.utc  # noqa: UP017
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "recgov"
NOV = date(2026, 11, 1)
T0 = datetime(2026, 11, 13, 12, 0, tzinfo=UTC)


def fixture_month(campground_id: int = 232447) -> CampgroundMonth:
    body = (FIXTURES / f"{campground_id}_2026-11.json").read_bytes()
    return parse_month(body, campground_id, NOV)


def make_snapshot(
    taken_at: datetime = T0,
    campground_id: int = 232447,
    origin: str = "real",
    month: CampgroundMonth | None = None,
) -> Snapshot:
    return Snapshot(
        taken_at=taken_at,
        origin=origin,  # type: ignore[arg-type]
        source="test fixture",
        month=month or fixture_month(campground_id),
    )


def tiny_month(
    campground_id: int = 232447, status: str = "available"
) -> CampgroundMonth:
    site = SiteMonth(
        campsite_id="1",
        site="001",
        loop="Loop A",
        site_type="STANDARD NONELECTRIC",
        nights={NOV + timedelta(days=17): status, NOV + timedelta(days=18): "reserved"},  # type: ignore[dict-item]
    )
    return CampgroundMonth(campground_id, NOV, (site,))
