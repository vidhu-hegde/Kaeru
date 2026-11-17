"""The replay source answers like Recreation.gov would, but from saved snapshots, and the
(fake) clock decides which snapshot is "now". It never invents an answer."""

from __future__ import annotations

import socket
from datetime import timedelta

import pytest
from snapshot_helpers import (
    NOV,
    T0,
    make_snapshot,
    tiny_month,
)

from monitor.clock import FakeClock
from monitor.errors import SourceUnavailable
from monitor.repository import SnapshotRepository
from monitor.source import AvailabilitySource, ReplaySource


@pytest.fixture
def repo(tmp_path):
    repo = SnapshotRepository(tmp_path)
    repo.save(make_snapshot(taken_at=T0, month=tiny_month(status="reserved")))
    repo.save(
        make_snapshot(
            taken_at=T0 + timedelta(minutes=5), month=tiny_month(), origin="synthetic"
        )
    )
    return repo


def test_it_is_an_availability_source(repo):
    assert isinstance(ReplaySource(repo, FakeClock(T0)), AvailabilitySource)


def test_it_answers_with_the_snapshot_that_is_current_on_the_clock(repo):
    clock = FakeClock(T0 + timedelta(minutes=2))
    source = ReplaySource(repo, clock)
    assert source.fetch_month(232447, NOV).sites[0].available_nights() == []
    clock.sleep(3 * 60)
    assert source.fetch_month(232447, NOV).sites[0].available_nights() != []


def test_the_answer_changes_exactly_when_the_next_snapshot_is_reached(repo):
    clock = FakeClock(T0 + timedelta(minutes=4, seconds=59))
    source = ReplaySource(repo, clock)
    assert source.fetch_snapshot(232447, NOV).taken_at == T0
    clock.sleep(1)
    assert source.fetch_snapshot(232447, NOV).taken_at == T0 + timedelta(minutes=5)


def test_the_snapshot_tells_us_when_it_was_taken_and_whether_it_is_real(repo):
    source = ReplaySource(repo, FakeClock(T0))
    first = source.fetch_snapshot(232447, NOV)
    assert (first.origin, first.taken_at) == ("real", T0)
    source = ReplaySource(repo, FakeClock(T0 + timedelta(hours=1)))
    assert source.fetch_snapshot(232447, NOV).origin == "synthetic"


def test_before_the_first_snapshot_there_is_no_answer(repo):
    source = ReplaySource(repo, FakeClock(T0 - timedelta(seconds=1)))
    with pytest.raises(SourceUnavailable, match="232447"):
        source.fetch_month(232447, NOV)


def test_a_campground_or_month_we_never_saved_has_no_answer(repo):
    source = ReplaySource(repo, FakeClock(T0 + timedelta(hours=1)))
    with pytest.raises(SourceUnavailable):
        source.fetch_month(232449, NOV)
    with pytest.raises(SourceUnavailable):
        source.fetch_month(232447, NOV.replace(month=12))


def test_it_keeps_answering_with_the_last_snapshot_as_time_passes(repo):
    """Old data stays the answer. The Monitor, not the source, decides it is too old."""
    source = ReplaySource(repo, FakeClock(T0 + timedelta(days=30)))
    assert source.fetch_snapshot(232447, NOV).taken_at == T0 + timedelta(minutes=5)


def test_replay_makes_no_network_connection(repo, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("replay must not touch the network")

    monkeypatch.setattr(socket, "socket", refuse)
    ReplaySource(repo, FakeClock(T0)).fetch_month(232447, NOV)
