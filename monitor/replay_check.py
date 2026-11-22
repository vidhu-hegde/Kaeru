"""The replay check behind the "Availability replay" row of `python -m eval.run_all`.

    python -m monitor.replay_check

Takes the real saved answers (`data/snapshots`) and, for each case, frees two nights of one site in a
made-up cancellation (labelled synthetic, see `inject.py`). The Monitor then replays that case on a
fake clock: a baseline poll, the poll that sees the cancellation, and two more. The target is "no
missed or double alerts", so each case must give:

- no opening on the baseline poll (the first look only learns what is already free),
- exactly one opening for the freed nights on the poll that sees the cancellation,
- nothing at all on the polls after it.

Nothing is written to the snapshot folder (every case works on a private copy), nothing touches the
network, and nothing is sent.
"""

from __future__ import annotations

import argparse
import tempfile
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from schemas import Provenance, Watch

from .campsites import load_campsites
from .clock import FakeClock
from .inject import inject_cancellation
from .monitor import Monitor
from .repository import SnapshotRepository
from .seen import MemorySeenStore
from .snapshot import Snapshot
from .source import ReplaySource

DEFAULT_FOLDER = Path(__file__).resolve().parents[1] / "data" / "snapshots"
_EVERYTHING = (datetime(2000, 1, 1, tzinfo=UTC), datetime(2100, 1, 1, tzinfo=UTC))


@dataclass
class ReplayCheck:
    cases: int = 0
    alerted_once: int = 0
    missed: list[str] = field(default_factory=list)
    doubled: list[str] = field(default_factory=list)
    false_alarms: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return (
            self.cases > 0
            and self.alerted_once == self.cases
            and not (self.missed or self.doubled or self.false_alarms)
        )

    def summary(self) -> str:
        return (
            f"{self.alerted_once} of {self.cases} made-up cancellations alerted exactly once; "
            f"{len(self.missed)} missed, {len(self.doubled)} double, "
            f"{len(self.false_alarms)} false alarms (synthetic cancellations on real saved answers)"
        )


def _cases(
    snapshots: list[Snapshot], wanted: int
) -> list[tuple[Snapshot, str, date, date]]:
    """Up to `wanted` (snapshot, site, first night, departure day): two reserved nights in a row,
    with no free night next to them, so the freed nights are an opening of their own."""
    found: list[tuple[Snapshot, str, date, date]] = []
    for snapshot in snapshots:
        for site in sorted(snapshot.month.sites, key=lambda s: int(s.campsite_id)):
            nights = site.nights
            for first in sorted(nights):
                second = first + timedelta(days=1)
                if nights.get(first) != "reserved" or nights.get(second) != "reserved":
                    continue
                before = nights.get(first - timedelta(days=1))
                after = nights.get(second + timedelta(days=1))
                if "available" in (before, after):
                    continue
                if (second + timedelta(days=1)).month != first.month:
                    continue  # the stay would reach into the next month, which is not saved
                found.append(
                    (snapshot, site.campsite_id, first, second + timedelta(days=1))
                )
                break  # one case per site
            if len(found) >= wanted:
                return found
    return found


def run(
    folder: Path = DEFAULT_FOLDER, cases: int = 20, step_minutes: float = 5.0
) -> ReplayCheck:
    saved = list(SnapshotRepository(folder).iter_range(*_EVERYTHING))
    if not saved:
        raise ValueError(f"no saved availability answers in {folder}")
    latest: dict[tuple[int, date], Snapshot] = {}
    for snapshot in saved:  # oldest first, so the newest answer of each month wins
        latest[(snapshot.month.campground_id, snapshot.month.month)] = snapshot
    chosen = _cases(list(latest.values()), cases)
    step = timedelta(minutes=step_minutes)
    campsites = load_campsites()
    result = ReplayCheck()
    for n, (base, site, first, departure) in enumerate(chosen):
        label = f"{base.month.campground_id}/{site} {first.isoformat()} to {departure.isoformat()}"
        result.cases += 1
        with tempfile.TemporaryDirectory(prefix="kaeru-replay-check-") as scratch:
            repo = SnapshotRepository(Path(scratch))
            repo.save(base)
            repo.save(
                inject_cancellation(base, site, first, departure, base.taken_at + step)
            )
            clock = FakeClock(base.taken_at)
            monitor = Monitor(ReplaySource(repo, clock), campsites, MemorySeenStore())
            # The watch covers the whole saved month, so a Monitor that reports what is already
            # free on its first look would be caught.
            month_start = base.month.month
            month_end = (month_start + timedelta(days=31)).replace(day=1) - timedelta(
                days=1
            )
            watch = Watch(
                watch_id=f"replay-check-{n}",
                nickname="replay check",
                campground_ids=(base.month.campground_id,),  # type: ignore[arg-type]
                start_date=month_start,
                end_date=month_end,
                min_nights=2,
                contact_ref="replay-check",
                provenance=Provenance(source="replay check", fetched_at=base.taken_at),
            )
            polls = []
            for _ in range(4):  # baseline, the cancellation, then two quiet polls
                polls.append(monitor.poll([watch], clock.now()))
                clock.advance(step.total_seconds())

        def ours(openings, site=site, first=first, departure=departure):
            return [
                o
                for o in openings
                if o.campsite_id == site
                and o.start_date == first
                and o.end_date == departure
            ]

        if polls[0]:
            result.false_alarms.append(f"{label}: reported on the first look")
        if any(o for p in polls[1:] for o in p if o not in ours(p)):
            result.false_alarms.append(
                f"{label}: reported something that was not freed"
            )
        seen = len(ours(polls[1]))
        if seen == 0:
            result.missed.append(label)
        elif seen > 1 or any(ours(p) for p in polls[2:]):
            result.doubled.append(label)
        elif not polls[0]:
            result.alerted_once += 1
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m monitor.replay_check")
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("--cases", type=int, default=20)
    args = parser.parse_args(argv)
    try:
        result = run(args.folder, args.cases)
    except ValueError as err:
        print(err)
        return 2
    print(result.summary())
    for line in [*result.missed, *result.doubled, *result.false_alarms]:
        print(f"  problem: {line}")
    return 0 if result.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
