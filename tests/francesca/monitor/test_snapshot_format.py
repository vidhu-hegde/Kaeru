"""A snapshot is one campground-month as it looked at one moment. Its file must round-trip exactly,
be byte-for-byte the same when saved twice, and say whether it is real or synthetic."""

from __future__ import annotations

import gzip
import json
from datetime import datetime, timedelta, timezone

import pytest
from snapshot_helpers import (
    NOV,
    T0,
    fixture_month,
    make_snapshot,
    tiny_month,
)

from monitor.snapshot import Snapshot, SnapshotFormatError, dump, load


def test_a_snapshot_survives_a_round_trip():
    snap = make_snapshot()
    assert load(dump(snap)) == snap


@pytest.mark.parametrize("campground_id", [232447, 232449, 232508, 234674])
def test_every_real_sample_round_trips(campground_id):
    snap = make_snapshot(campground_id=campground_id)
    again = load(dump(snap))
    assert again.month.sites == snap.month.sites
    assert again.month.has_data == snap.month.has_data


def test_the_same_snapshot_gives_the_same_bytes():
    assert dump(make_snapshot()) == dump(make_snapshot())


def test_the_file_is_gzipped_json_with_a_version_and_the_label():
    data = json.loads(gzip.decompress(dump(make_snapshot(origin="synthetic"))))
    assert data["snapshot_version"] == 1
    assert data["origin"] == "synthetic"
    assert data["campground_id"] == 232447
    assert data["month"] == "2026-11"
    assert data["taken_at"] == "2026-11-13T12:00:00+00:00"
    assert data["source"] == "test fixture"


def test_a_closed_campground_with_no_nights_round_trips():
    snap = make_snapshot(campground_id=232449)
    assert not snap.month.has_data
    assert not load(dump(snap)).month.has_data


def test_an_unknown_status_is_kept_not_turned_into_available():
    snap = make_snapshot(month=tiny_month(status="unknown"))
    again = load(dump(snap))
    assert again.month.sites[0].available_nights() == []
    assert again.month.sites[0].nights[NOV + timedelta(days=17)] == "unknown"


def test_taken_at_needs_a_timezone():
    with pytest.raises(ValueError, match="timezone"):
        make_snapshot(taken_at=datetime(2026, 11, 13, 12, 0))


def test_origin_must_be_real_or_synthetic():
    with pytest.raises(ValueError, match="origin"):
        make_snapshot(origin="maybe")


def test_the_snapshot_cannot_be_edited():
    with pytest.raises(AttributeError):
        make_snapshot().origin = "synthetic"  # type: ignore[misc]


def test_a_time_with_an_offset_is_stored_as_utc():
    plus2 = timezone(timedelta(hours=2))
    snap = make_snapshot(taken_at=datetime(2026, 11, 13, 14, 0, tzinfo=plus2))
    assert snap.taken_at == T0
    assert load(dump(snap)).taken_at == T0


def _rewrite(snap: Snapshot, **changes) -> bytes:
    data = json.loads(gzip.decompress(dump(snap)))
    data.update(changes)
    return gzip.compress(json.dumps(data).encode())


@pytest.mark.parametrize(
    "bad",
    [
        b"not gzip at all",
        gzip.compress(b"not json"),
        gzip.compress(b"[1, 2, 3]"),
    ],
)
def test_garbage_is_a_format_error(bad):
    with pytest.raises(SnapshotFormatError):
        load(bad)


@pytest.mark.parametrize(
    "changes",
    [
        {"snapshot_version": 2},
        {"origin": "maybe"},
        {"taken_at": "2026-11-13T12:00:00"},  # no timezone
        {"month": "November"},
        {"campground_id": "x"},
        {"sites": "none"},
    ],
)
def test_a_wrong_field_is_a_format_error(changes):
    with pytest.raises(SnapshotFormatError):
        load(_rewrite(make_snapshot(), **changes))


def test_a_missing_field_is_a_format_error():
    data = json.loads(gzip.decompress(dump(make_snapshot())))
    del data["origin"]
    with pytest.raises(SnapshotFormatError, match="origin"):
        load(gzip.compress(json.dumps(data).encode()))


def test_a_night_with_an_unknown_status_word_is_a_format_error():
    data = json.loads(gzip.decompress(dump(make_snapshot())))
    first = data["sites"][0]
    first["nights"][next(iter(first["nights"]))] = "free"
    with pytest.raises(SnapshotFormatError, match="status"):
        load(gzip.compress(json.dumps(data).encode()))


def test_the_sites_and_nights_are_written_in_a_stable_order():
    data = json.loads(gzip.decompress(dump(make_snapshot())))
    ids = [s["campsite_id"] for s in data["sites"]]
    assert ids == sorted(ids)
    for site in data["sites"]:
        assert list(site["nights"]) == sorted(site["nights"])
    assert fixture_month().sites  # the sample is not empty
