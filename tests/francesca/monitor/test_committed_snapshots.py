"""The snapshots committed in data/snapshots/ are what the demo and teammates replay. They must
load, be small, be labelled, and not include the raw probe answers."""

from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

from monitor.clock import FakeClock
from monitor.repository import SnapshotRepository
from monitor.source import ReplaySource

ROOT = Path(__file__).resolve().parents[3] / "data" / "snapshots"
NOV = date(2026, 11, 1)
UTC = timezone.utc  # noqa: UP017
EVERYTHING = (datetime(2026, 1, 1, tzinfo=UTC), datetime(2030, 1, 1, tzinfo=UTC))


def test_the_four_real_campground_answers_from_13_november_are_committed():
    found = list(SnapshotRepository(ROOT).iter_range(*EVERYTHING))
    real = [s for s in found if s.origin == "real"]
    assert {s.month.campground_id for s in real} == {232447, 232449, 232508, 234674}
    assert {s.taken_at.date() for s in real} == {date(2026, 11, 13)}
    assert all(s.month.month == NOV for s in real)


def test_every_committed_snapshot_says_where_it_came_from():
    for s in SnapshotRepository(ROOT).iter_range(*EVERYTHING):
        assert s.origin in ("real", "synthetic")
        assert s.source.strip()


def test_the_committed_snapshots_are_small():
    total = sum(p.stat().st_size for p in ROOT.rglob("*.json.gz"))
    assert 0 < total < 400_000, f"{total} bytes"


def test_the_raw_probe_answers_are_not_committed_as_snapshots():
    """`data/snapshots/probe/` may exist on a developer's machine, but git ignores it."""
    outside_probe = [
        p for p in ROOT.rglob("*_raw.json") if "probe" not in p.relative_to(ROOT).parts
    ]
    assert not outside_probe
    assert not [
        p for p in ROOT.rglob("robots.txt") if "probe" not in p.relative_to(ROOT).parts
    ]


def test_only_upper_pines_has_free_nights_in_the_real_answers():
    """Seen on 13 Nov 2026: the other three campgrounds are closed for the season."""
    repo = SnapshotRepository(ROOT)
    clock = FakeClock(datetime(2026, 11, 14, tzinfo=UTC))
    source = ReplaySource(repo, clock)

    def free_nights(campground_id: int) -> int:
        month = source.fetch_month(campground_id, NOV)
        return sum(len(site.available_nights()) for site in month.sites)

    assert free_nights(232447) > 0
    assert [free_nights(c) for c in (232449, 232508, 234674)] == [0, 0, 0]
