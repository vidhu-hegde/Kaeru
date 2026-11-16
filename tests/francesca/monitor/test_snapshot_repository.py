"""Saving and finding snapshots on disk. Saving is idempotent, and a damaged file is an error,
never silently skipped (a skipped file would look like a night with no change)."""

from __future__ import annotations

from datetime import timedelta, timezone

import pytest
from snapshot_helpers import (
    NOV,
    T0,
    make_snapshot,
    tiny_month,
)

from monitor.repository import SnapshotConflict, SnapshotRepository
from monitor.snapshot import SnapshotFormatError


@pytest.fixture
def repo(tmp_path):
    return SnapshotRepository(tmp_path / "snapshots")


def test_a_snapshot_is_saved_under_its_utc_day_with_a_readable_name(repo):
    path = repo.save(make_snapshot())
    assert path == repo.root / "2026-11-13" / "232447_2026-11_1200.json.gz"
    assert path.exists()


def test_the_day_folder_uses_utc(repo):
    late = T0.replace(hour=23, minute=30).astimezone(timezone(timedelta(hours=-5)))
    path = repo.save(make_snapshot(taken_at=late))
    assert path.parent.name == "2026-11-13"
    assert path.name.endswith("_2330.json.gz")


def test_saving_the_same_snapshot_twice_adds_no_file(repo):
    first = repo.save(make_snapshot())
    second = repo.save(make_snapshot())
    assert first == second
    assert len(list(repo.root.rglob("*.json.gz"))) == 1


def test_a_different_snapshot_in_the_same_minute_is_a_conflict(repo):
    repo.save(make_snapshot(month=tiny_month(status="available")))
    with pytest.raises(SnapshotConflict):
        repo.save(make_snapshot(month=tiny_month(status="reserved")))


def test_two_minutes_are_two_files(repo):
    repo.save(make_snapshot(taken_at=T0))
    repo.save(make_snapshot(taken_at=T0 + timedelta(minutes=5)))
    assert len(list(repo.root.rglob("*.json.gz"))) == 2


def test_no_temporary_file_is_left_behind(repo):
    repo.save(make_snapshot())
    assert [p.name for p in repo.root.rglob("*") if p.is_file()] == [
        "232447_2026-11_1200.json.gz"
    ]


def test_latest_is_the_newest_one(repo):
    repo.save(make_snapshot(taken_at=T0, month=tiny_month(status="reserved")))
    newer = make_snapshot(taken_at=T0 + timedelta(hours=1), month=tiny_month())
    repo.save(newer)
    assert repo.latest(232447, NOV) == newer


def test_latest_at_a_time_ignores_later_snapshots(repo):
    old = make_snapshot(taken_at=T0, month=tiny_month(status="reserved"))
    repo.save(old)
    repo.save(make_snapshot(taken_at=T0 + timedelta(hours=1), month=tiny_month()))
    assert repo.latest(232447, NOV, at=T0 + timedelta(minutes=59)) == old
    assert repo.latest(232447, NOV, at=T0) == old


def test_latest_before_the_first_snapshot_is_none(repo):
    repo.save(make_snapshot())
    assert repo.latest(232447, NOV, at=T0 - timedelta(seconds=1)) is None


def test_latest_for_another_campground_or_month_is_none(repo):
    repo.save(make_snapshot())
    assert repo.latest(232449, NOV) is None
    assert repo.latest(232447, NOV.replace(month=12)) is None


def test_latest_in_an_empty_or_missing_folder_is_none(repo):
    assert repo.latest(232447, NOV) is None


def test_iter_range_goes_in_time_order_across_days(repo):
    times = [T0 + timedelta(days=1, hours=1), T0, T0 + timedelta(minutes=5)]
    for t in times:
        repo.save(make_snapshot(taken_at=t, month=tiny_month()))
    got = [s.taken_at for s in repo.iter_range(T0, T0 + timedelta(days=2))]
    assert got == sorted(times)


def test_iter_range_includes_the_start_and_leaves_out_the_end(repo):
    for minutes in (0, 5, 10):
        repo.save(
            make_snapshot(taken_at=T0 + timedelta(minutes=minutes), month=tiny_month())
        )
    got = [s.taken_at for s in repo.iter_range(T0, T0 + timedelta(minutes=10))]
    assert got == [T0, T0 + timedelta(minutes=5)]


def test_iter_range_can_pick_one_campground(repo):
    repo.save(make_snapshot(campground_id=232447))
    repo.save(make_snapshot(campground_id=232449))
    got = list(repo.iter_range(T0, T0 + timedelta(days=1), campground_id=232449))
    assert [s.month.campground_id for s in got] == [232449]


def test_folders_and_files_that_are_not_snapshots_are_ignored(repo):
    repo.save(make_snapshot())
    (repo.root / "probe" / "2026-11-13").mkdir(parents=True)
    (repo.root / "probe" / "2026-11-13" / "232447_2026-11_raw.json").write_text("{}")
    (repo.root / "README.md").write_text("notes")
    (repo.root / "2026-11-13" / "notes.txt").write_text("hi")
    assert len(list(repo.iter_range(T0, T0 + timedelta(days=1)))) == 1


def test_a_damaged_file_is_an_error_that_names_the_file(repo):
    path = repo.save(make_snapshot())
    path.write_bytes(b"damaged")
    with pytest.raises(SnapshotFormatError, match="232447_2026-11_1200"):
        list(repo.iter_range(T0, T0 + timedelta(days=1)))
    with pytest.raises(SnapshotFormatError, match="232447_2026-11_1200"):
        repo.latest(232447, NOV)


def test_a_file_whose_name_disagrees_with_its_content_is_an_error(repo):
    path = repo.save(make_snapshot())
    path.rename(path.with_name("232449_2026-11_1200.json.gz"))
    with pytest.raises(SnapshotFormatError, match="name"):
        list(repo.iter_range(T0, T0 + timedelta(days=1)))
