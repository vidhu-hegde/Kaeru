"""What the Monitor remembers between polls, so the same opening is never reported twice.

  baselined: "<watch>|<campground>" pairs we have already looked at once (first look only learns)
  open:      opening_id -> who it is for and when it first appeared (kept while it stays free)

The file store survives a restart. A damaged file is an error and is NOT replaced by an empty
state: an empty state would make every free site look new and alert everyone again.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Protocol

STATE_VERSION = 1


class SeenStoreError(Exception):
    """The saved state is damaged or from another version."""


@dataclass(frozen=True)
class OpenEntry:
    watch_id: str
    campground_id: int
    first_seen_at: datetime


@dataclass
class SeenState:
    baselined: set[str] = field(default_factory=set)
    open: dict[str, OpenEntry] = field(default_factory=dict)


class SeenStore(Protocol):
    def load(self) -> SeenState: ...
    def save(self, state: SeenState) -> None: ...


class MemorySeenStore:
    def __init__(self) -> None:
        self._state = SeenState()

    def load(self) -> SeenState:
        return SeenState(set(self._state.baselined), dict(self._state.open))

    def save(self, state: SeenState) -> None:
        self._state = SeenState(set(state.baselined), dict(state.open))


class JsonFileSeenStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> SeenState:
        if not self.path.exists():
            return SeenState()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
                raise ValueError("not a version 1 state file")
            baselined = data["baselined"]
            if not isinstance(baselined, list):
                raise TypeError("'baselined' must be a list")
            opened = {}
            for key, entry in data["open"].items():
                when = datetime.fromisoformat(entry["first_seen_at"])
                if when.tzinfo is None:
                    raise ValueError(f"{key}: first_seen_at has no timezone")
                opened[key] = OpenEntry(
                    str(entry["watch_id"]), int(entry["campground_id"]), when
                )
            return SeenState({str(b) for b in baselined}, opened)
        except (ValueError, KeyError, TypeError, AttributeError) as err:
            raise SeenStoreError(f"{self.path.name}: {err}") from err

    def save(self, state: SeenState) -> None:
        data = {
            "version": STATE_VERSION,
            "baselined": sorted(state.baselined),
            "open": {
                key: {
                    "watch_id": e.watch_id,
                    "campground_id": e.campground_id,
                    "first_seen_at": e.first_seen_at.isoformat(),
                }
                for key, e in sorted(state.open.items())
            },
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        temporary.write_text(
            json.dumps(data, sort_keys=True, indent=1), encoding="utf-8"
        )
        os.replace(temporary, self.path)
