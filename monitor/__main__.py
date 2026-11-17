"""Replay saved availability through the Monitor, optionally with a made-up cancellation.

    python -m monitor --replay data/snapshots --inject-cancellation 100 2026-11-20 2026-11-22

This is a REPLAY of saved answers, not live (docs/decisions/006-availability-source.md). Real
answers are labelled real; the cancellation is labelled synthetic. Nothing is written to the
snapshot folder and nothing is sent anywhere: it prints the Opening and the Orchestrator event it
would produce.

Replay starts when the newest saved answer was taken, then polls every `--interval-minutes`.
The first poll only learns what is already free; the cancellation appears one interval later.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from pydantic import ValidationError

from orchestrator.events import opening_found_event
from schemas import Watch

from .campsites import load_campsites
from .clock import FakeClock
from .inject import InjectionError, inject_cancellation
from .monitor import Monitor
from .repository import SnapshotRepository
from .schedule import run_schedule
from .seen import MemorySeenStore
from .snapshot import SnapshotFormatError
from .source import ReplaySource

DEMO_WATCH = Path(__file__).with_name("demo_watch.json")
_EVERYTHING = (datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))


def _fail(message: str) -> int:
    print(f"STOPPED: {message}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m monitor", description=__doc__.splitlines()[0]
    )
    parser.add_argument(
        "--replay", type=Path, required=True, help="folder with saved snapshots"
    )
    parser.add_argument(
        "--watch", type=Path, default=DEMO_WATCH, help="a Watch as JSON"
    )
    parser.add_argument(
        "--inject-cancellation",
        nargs=3,
        metavar=("CAMPSITE_ID", "FIRST_NIGHT", "DEPARTURE_DAY"),
        help="free these nights of one site, in a synthetic snapshot",
    )
    parser.add_argument("--interval-minutes", type=float, default=5.0)
    args = parser.parse_args(argv)

    injection = None
    if args.inject_cancellation:
        campsite_id, first, last = args.inject_cancellation
        try:
            injection = (
                campsite_id,
                date.fromisoformat(first),
                date.fromisoformat(last),
            )
        except ValueError:
            parser.error("the nights must be dates like 2026-11-20")
    if args.interval_minutes <= 0:
        parser.error("--interval-minutes must be more than 0")

    try:
        watch = Watch.model_validate_json(args.watch.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as err:
        return _fail(f"cannot read the watch file {args.watch}: {err}")

    try:
        saved = SnapshotRepository(args.replay)
        snapshots = [
            s
            for campground_id in watch.campground_ids
            for s in saved.iter_range(*_EVERYTHING, campground_id=campground_id)
        ]
    except SnapshotFormatError as err:
        return _fail(f"a snapshot file is damaged: {err}")
    if not snapshots:
        return _fail(f"no snapshots for the watch's campgrounds in {args.replay}")

    started = max(s.taken_at for s in snapshots)
    interval = timedelta(minutes=args.interval_minutes)
    with tempfile.TemporaryDirectory() as scratch:
        replay = SnapshotRepository(Path(scratch))
        for snapshot in snapshots:
            replay.save(
                snapshot
            )  # a private copy: the snapshot folder is never written
        if injection:
            campsite_id, first, last = injection
            base = next(
                (
                    candidate
                    for campground_id in watch.campground_ids
                    if (candidate := replay.latest(campground_id, first.replace(day=1)))
                    and any(x.campsite_id == campsite_id for x in candidate.month.sites)
                ),
                None,
            )
            if base is None:
                return _fail(
                    f"campsite {campsite_id} is not in the saved answers for this watch"
                )
            try:
                replay.save(
                    inject_cancellation(
                        base, campsite_id, first, last, started + interval
                    )
                )
            except InjectionError as err:
                return _fail(str(err))

        clock = FakeClock(started)
        monitor = Monitor(
            ReplaySource(replay, clock), load_campsites(), MemorySeenStore()
        )
        print(
            "REPLAY of saved answers (not live). Real answers are labelled real; "
            "a made-up cancellation is labelled synthetic."
        )

        def poll(now: datetime):
            openings = monitor.poll([watch], now)
            print(f"poll {now.isoformat()}: {len(openings)} new opening(s)")
            for warning in monitor.warnings:
                print(f"WARNING: {warning}")
            return openings

        report = run_schedule(
            poll, clock, interval.total_seconds(), started + 2 * interval
        )

    for when, opening in report.found:
        print(f"Opening: {opening.model_dump_json()}")
        event = opening_found_event(opening, watch.trip_id or watch.watch_id, when)
        print(f"Event: {event.model_dump_json()}")
    print(
        f"{len(report.found)} opening(s), {len(report.found)} event(s) in this replay."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
