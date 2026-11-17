"""`python -m monitor --replay <snapshots>`: replay saved answers, optionally inject a labelled
synthetic cancellation, and print what the Monitor and the Orchestrator's event would be."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from monitor_helpers import T0, make_snapshot_of, make_watch, nights, nov, site

from monitor.__main__ import main
from monitor.repository import SnapshotRepository
from schemas import Event

ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture
def snapshots(tmp_path):
    folder = tmp_path / "snapshots"
    SnapshotRepository(folder).save(
        make_snapshot_of([site("100", nights()), site("101", nights((20, 21)))])
    )
    return folder


@pytest.fixture
def watch_file(tmp_path):
    path = tmp_path / "watch.json"
    path.write_text(make_watch().model_dump_json())
    return path


def run(capsys, snapshots, watch_file, *extra):
    code = main(["--replay", str(snapshots), "--watch", str(watch_file), *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def lines(out: str, prefix: str) -> list[str]:
    return [line for line in out.splitlines() if line.startswith(prefix)]


def test_a_replay_with_an_injected_cancellation_prints_one_opening_and_one_event(
    capsys, snapshots, watch_file
):
    code, out, _ = run(
        capsys,
        snapshots,
        watch_file,
        "--inject-cancellation",
        "100",
        "2026-11-20",
        "2026-11-22",
    )
    assert code == 0
    openings = lines(out, "Opening: ")
    events = lines(out, "Event: ")
    assert len(openings) == 1
    assert len(events) == 1
    opening = json.loads(openings[0].removeprefix("Opening: "))
    assert (opening["campsite_id"], opening["start_date"], opening["end_date"]) == (
        "100",
        "2026-11-20",
        "2026-11-22",
    )
    assert "[synthetic]" in opening["provenance"]["source"]
    event = Event.model_validate_json(events[0].removeprefix("Event: "))
    assert event.type == "OpeningFound"


def test_the_output_says_it_is_a_replay_and_not_live(capsys, snapshots, watch_file):
    _, out, _ = run(
        capsys,
        snapshots,
        watch_file,
        "--inject-cancellation",
        "100",
        "2026-11-20",
        "2026-11-22",
    )
    assert "REPLAY" in out
    assert "not live" in out
    assert "synthetic" in out


def test_a_site_that_is_already_free_in_the_real_answers_is_not_reported(
    capsys, snapshots, watch_file
):
    """Site 101 is free on 20 and 21 in the saved answer: that is the baseline, not news."""
    _, out, _ = run(capsys, snapshots, watch_file)
    assert lines(out, "Opening: ") == []
    assert lines(out, "Event: ") == []


def test_the_replay_never_writes_into_the_snapshot_folder(
    capsys, snapshots, watch_file
):
    before = sorted(p.name for p in snapshots.rglob("*"))
    run(
        capsys,
        snapshots,
        watch_file,
        "--inject-cancellation",
        "100",
        "2026-11-20",
        "2026-11-22",
    )
    assert sorted(p.name for p in snapshots.rglob("*")) == before


def test_an_unknown_campsite_is_an_error_and_prints_no_opening(
    capsys, snapshots, watch_file
):
    code, out, err = run(
        capsys,
        snapshots,
        watch_file,
        "--inject-cancellation",
        "999",
        "2026-11-20",
        "2026-11-22",
    )
    assert code == 2
    assert "999" in err
    assert lines(out, "Opening: ") == []


def test_freeing_a_night_that_is_already_free_is_an_error(
    capsys, snapshots, watch_file
):
    code, _, err = run(
        capsys,
        snapshots,
        watch_file,
        "--inject-cancellation",
        "101",
        "2026-11-20",
        "2026-11-22",
    )
    assert code == 2
    assert "already" in err


def test_an_empty_snapshot_folder_is_an_error(capsys, tmp_path, watch_file):
    code, _, err = run(capsys, tmp_path / "empty", watch_file)
    assert code == 2
    assert "snapshot" in err.lower()


def test_a_bad_watch_file_is_an_error(capsys, snapshots, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    code, _, err = run(capsys, snapshots, bad)
    assert code == 2
    assert "watch" in err.lower()


def test_dates_must_be_real_dates(capsys, snapshots, watch_file):
    with pytest.raises(SystemExit):
        run(
            capsys,
            snapshots,
            watch_file,
            "--inject-cancellation",
            "100",
            "soon",
            "later",
        )


def test_the_event_id_is_stable_so_a_second_run_gives_the_same_event(
    capsys, snapshots, watch_file
):
    args = ("--inject-cancellation", "100", "2026-11-20", "2026-11-22")
    _, first, _ = run(capsys, snapshots, watch_file, *args)
    _, second, _ = run(capsys, snapshots, watch_file, *args)
    assert lines(first, "Event: ") == lines(second, "Event: ")


def test_the_module_can_be_run_from_the_command_line():
    done = subprocess.run(
        [sys.executable, "-m", "monitor", "--help"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0
    assert "--replay" in done.stdout
    assert "--live" not in done.stdout


def test_the_demo_watch_file_is_a_valid_watch():
    from schemas import Watch

    path = ROOT / "monitor" / "demo_watch.json"
    watch = Watch.model_validate_json(path.read_text())
    assert watch.campground_ids == (232447,)


def test_the_demo_command_on_the_real_snapshots_prints_one_opening_and_one_event(
    capsys,
):
    """The command from the Phase 4 'done when': real answers of 13 Nov plus one cancellation."""
    code = main(
        [
            "--replay",
            str(ROOT / "data" / "snapshots"),
            "--inject-cancellation",
            "100",
            "2026-11-20",
            "2026-11-22",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert len(lines(out, "Opening: ")) == 1
    assert len(lines(out, "Event: ")) == 1
    assert T0 and nov(1)
