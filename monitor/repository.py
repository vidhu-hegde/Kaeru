"""Snapshots on disk: one gzipped file per campground-month per moment.

    <root>/<YYYY-MM-DD>/<campground_id>_<YYYY-MM>_<HHMM>.json.gz        (day and time in UTC)

Saving is idempotent. A damaged file is an error and is never skipped: a skipped file would look
like "nothing changed" and could hide a cancellation. Anything that does not match the naming
(for example the `probe/` folder of raw answers) is ignored.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

from .snapshot import Snapshot, SnapshotFormatError, dump, load

_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_FILE = re.compile(r"^(\d+)_(\d{4}-\d{2})_(\d{4})\.json\.gz$")


class SnapshotConflict(Exception):
    """A different snapshot already exists for the same campground, month and minute."""


class SnapshotRepository:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)

    @staticmethod
    def _name(snapshot: Snapshot) -> str:
        m = snapshot.month
        return f"{m.campground_id}_{m.month:%Y-%m}_{snapshot.taken_at:%H%M}.json.gz"

    def save(self, snapshot: Snapshot) -> Path:
        folder = self.root / f"{snapshot.taken_at:%Y-%m-%d}"
        path = folder / self._name(snapshot)
        data = dump(snapshot)
        if path.exists():
            if path.read_bytes() == data:
                return path
            raise SnapshotConflict(f"{path} already holds a different snapshot")
        folder.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_bytes(data)
        os.replace(temporary, path)
        return path

    def _files(self) -> list[tuple[Path, int, str]]:
        """(path, campground_id, 'YYYY-MM'), oldest first. Only files that look like snapshots."""
        if not self.root.is_dir():
            return []
        found = []
        for day in sorted(
            p for p in self.root.iterdir() if p.is_dir() and _DAY.match(p.name)
        ):
            for path in sorted(day.iterdir(), key=lambda p: p.name.rsplit("_", 1)[-1]):
                match = _FILE.match(path.name)
                if match:
                    found.append((path, int(match[1]), match[2]))
        return found

    @staticmethod
    def _read(path: Path) -> Snapshot:
        try:
            snapshot = load(path.read_bytes())
        except SnapshotFormatError as err:
            raise SnapshotFormatError(f"{path.name}: {err}") from err
        if (
            path.parent.name != f"{snapshot.taken_at:%Y-%m-%d}"
            or path.name != SnapshotRepository._name(snapshot)
        ):
            raise SnapshotFormatError(
                f"{path.name}: the file name does not match its content"
            )
        return snapshot

    def latest(
        self, campground_id: int, month: date, at: datetime | None = None
    ) -> Snapshot | None:
        """The newest snapshot of this campground-month, at or before `at` (default: any time)."""
        wanted = f"{month:%Y-%m}"
        for path, cid, mon in reversed(self._files()):
            if cid != campground_id or mon != wanted:
                continue
            snapshot = self._read(path)
            if at is None or snapshot.taken_at <= at:
                return snapshot
        return None

    def iter_range(
        self, start: datetime, end: datetime, campground_id: int | None = None
    ) -> Iterator[Snapshot]:
        """Snapshots with start <= taken_at < end, oldest first."""
        first_day = start.astimezone(UTC).date()
        last_day = end.astimezone(UTC).date()
        for path, cid, _month in self._files():
            if campground_id is not None and cid != campground_id:
                continue
            if not first_day <= date.fromisoformat(path.parent.name) <= last_day:
                continue
            snapshot = self._read(path)
            if start <= snapshot.taken_at < end:
                yield snapshot
