"""Turn the raw answers saved by the one-off probe into snapshot files. Local files only: this
never calls Recreation.gov.

    python -m monitor.import_raw --raw data/snapshots/probe/2026-11-13 --out data/snapshots
    python -m monitor.import_raw --raw <folder> --taken-at 2026-11-13T12:00:00+00:00

Every campground answer is read and checked first. If one is bad, nothing is written. The default
time is when each raw file was saved. The snapshots are labelled "real".
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path

from schemas.base import CAMPGROUND_NAMES

from .errors import SourceError
from .recgov_parser import parse_month
from .repository import SnapshotRepository
from .snapshot import Snapshot

SOURCE = "recreation.gov availability endpoint, one-off probe (docs/decisions/006-availability-source.md)"
_RAW = re.compile(r"^(\d+)_(\d{4})-(\d{2})_raw\.json$")


def _aware(text: str) -> datetime:
    when = datetime.fromisoformat(text)
    if when.tzinfo is None:
        raise argparse.ArgumentTypeError(
            "needs a timezone, for example 2026-11-13T12:00:00+00:00"
        )
    return when


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--raw", type=Path, required=True, help="folder with the raw answers"
    )
    parser.add_argument("--out", type=Path, default=Path("data/snapshots"))
    parser.add_argument(
        "--taken-at",
        type=_aware,
        help="when the answers were taken (default: file time)",
    )
    args = parser.parse_args(argv)

    snapshots: list[Snapshot] = []
    for path in sorted(args.raw.glob("*_raw.json")):
        match = _RAW.match(path.name)
        if not match:
            continue
        campground_id = int(match[1])
        if campground_id not in CAMPGROUND_NAMES:
            print(
                f"STOPPED: {path.name}: campground {campground_id} is not one of ours",
                file=sys.stderr,
            )
            return 2
        month = date(int(match[2]), int(match[3]), 1)
        try:
            parsed = parse_month(path.read_bytes(), campground_id, month)
        except SourceError as err:
            print(f"STOPPED: {path.name}: {type(err).__name__}: {err}", file=sys.stderr)
            return 2
        taken_at = args.taken_at or datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        snapshots.append(Snapshot(taken_at, "real", SOURCE, parsed))
    if not snapshots:
        print(f"STOPPED: no *_raw.json answers in {args.raw}", file=sys.stderr)
        return 2

    repository = SnapshotRepository(args.out)
    for snapshot in snapshots:
        print(repository.save(snapshot))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
