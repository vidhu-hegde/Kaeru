"""`python -m monitor.import_raw` turns the raw answers saved by the one-off probe into snapshot
files. It reads local files only and never calls Recreation.gov."""

from __future__ import annotations

import os
import shutil
import socket
from datetime import timedelta

import pytest
from snapshot_helpers import FIXTURES, NOV, T0

from monitor.import_raw import main
from monitor.repository import SnapshotRepository

IDS = (232447, 232449, 232508, 234674)


@pytest.fixture
def raw(tmp_path):
    folder = tmp_path / "raw"
    folder.mkdir()
    for campground_id in IDS:
        shutil.copy(
            FIXTURES / f"{campground_id}_2026-11.json",
            folder / f"{campground_id}_2026-11_raw.json",
        )
    (folder / "robots.txt").write_text("User-agent: *\nDisallow: /api\n")
    return folder


def run(raw, out, *extra):
    return main(["--raw", str(raw), "--out", str(out), *extra])


def test_each_raw_answer_becomes_one_real_snapshot(raw, tmp_path):
    out = tmp_path / "snapshots"
    assert run(raw, out, "--taken-at", "2026-11-13T12:00:00+00:00") == 0
    repo = SnapshotRepository(out)
    got = list(repo.iter_range(T0, T0 + timedelta(minutes=1)))
    assert sorted(s.month.campground_id for s in got) == sorted(IDS)
    assert {s.origin for s in got} == {"real"}
    assert all("probe" in s.source for s in got)


def test_the_default_time_is_when_the_raw_file_was_saved(raw, tmp_path):
    stamp = T0.timestamp()
    for path in raw.glob("*_raw.json"):
        os.utime(path, (stamp, stamp))
    out = tmp_path / "snapshots"
    assert run(raw, out) == 0
    assert SnapshotRepository(out).latest(232447, NOV).taken_at == T0


def test_running_it_twice_adds_nothing(raw, tmp_path):
    out = tmp_path / "snapshots"
    args = ("--taken-at", "2026-11-13T12:00:00+00:00")
    assert run(raw, out, *args) == 0
    assert run(raw, out, *args) == 0
    assert len(list(out.rglob("*.json.gz"))) == len(IDS)


def test_one_bad_answer_stops_everything_and_writes_nothing(raw, tmp_path, capsys):
    (raw / "232508_2026-11_raw.json").write_text("<html>blocked</html>")
    out = tmp_path / "snapshots"
    assert run(raw, out, "--taken-at", "2026-11-13T12:00:00+00:00") == 2
    assert "232508" in capsys.readouterr().err
    assert not list(out.rglob("*.json.gz"))


def test_a_time_without_a_timezone_is_refused(raw, tmp_path, capsys):
    with pytest.raises(SystemExit):
        run(raw, tmp_path / "s", "--taken-at", "2026-11-13T12:00:00")


def test_an_unknown_campground_file_is_refused(raw, tmp_path, capsys):
    (raw / "999999_2026-11_raw.json").write_text("{}")
    assert run(raw, tmp_path / "s", "--taken-at", "2026-11-13T12:00:00+00:00") == 2
    assert "999999" in capsys.readouterr().err


def test_an_empty_folder_is_an_error_not_a_silent_success(tmp_path, capsys):
    (tmp_path / "raw").mkdir()
    assert (
        run(tmp_path / "raw", tmp_path / "s", "--taken-at", "2026-11-13T12:00:00+00:00")
        == 2
    )


def test_it_makes_no_network_connection(raw, tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("import_raw must not touch the network")

    monkeypatch.setattr(socket, "socket", refuse)
    assert run(raw, tmp_path / "s", "--taken-at", "2026-11-13T12:00:00+00:00") == 0
