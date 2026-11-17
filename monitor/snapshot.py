"""A snapshot: one campground-month as it looked at one moment, and its file format.

File: gzipped JSON, written the same way every time (sorted, no spaces, no gzip timestamp), so saving
the same snapshot twice gives identical bytes. Plain description of version 1:

    {"snapshot_version": 1, "campground_id": 232447, "month": "2026-11",
     "taken_at": "2026-11-13T12:00:00+00:00", "origin": "real" | "synthetic", "source": "...",
     "sites": [{"campsite_id": "...", "site": "...", "loop": "...", "site_type": "...",
                "nights": {"2026-11-17": "available", ...}}]}

`origin` says whether the answer came from Recreation.gov ("real") or was made by us for a test or
demo ("synthetic"). Every result built on a snapshot must carry that label (docs/decisions/006).
Statuses are the normalised words from `recgov_parser`; an unknown status stays "unknown" and is
never turned into "available".
"""

from __future__ import annotations

import gzip
import json
import zlib
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any, Literal, get_args

from .errors import SourceError
from .recgov_parser import CampgroundMonth, NightStatus, SiteMonth

SNAPSHOT_VERSION = 1
Origin = Literal["real", "synthetic"]
ORIGINS: tuple[str, ...] = get_args(Origin)
STATUSES: tuple[str, ...] = get_args(NightStatus)


class SnapshotFormatError(SourceError):
    """A snapshot file is damaged, from another version, or not what its name says."""


@dataclass(frozen=True)
class Snapshot:
    taken_at: datetime
    origin: Origin
    source: str
    month: CampgroundMonth

    def __post_init__(self) -> None:
        if self.taken_at.tzinfo is None:
            raise ValueError("taken_at needs a timezone")
        if self.origin not in ORIGINS:
            raise ValueError(f"origin must be one of {ORIGINS}, not {self.origin!r}")
        # Stored in UTC, with the sites in a fixed order, so equal snapshots compare equal.
        object.__setattr__(self, "taken_at", self.taken_at.astimezone(UTC))
        ordered = tuple(sorted(self.month.sites, key=lambda s: s.campsite_id))
        object.__setattr__(self, "month", replace(self.month, sites=ordered))


def dump(snapshot: Snapshot) -> bytes:
    month = snapshot.month
    data = {
        "snapshot_version": SNAPSHOT_VERSION,
        "campground_id": month.campground_id,
        "month": f"{month.month:%Y-%m}",
        "taken_at": snapshot.taken_at.isoformat(),
        "origin": snapshot.origin,
        "source": snapshot.source,
        "sites": [
            {
                "campsite_id": site.campsite_id,
                "site": site.site,
                "loop": site.loop,
                "site_type": site.site_type,
                "nights": {n.isoformat(): s for n, s in sorted(site.nights.items())},
            }
            for site in month.sites
        ],
    }
    text = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return gzip.compress(text.encode(), mtime=0)


def _field(data: dict[str, Any], name: str, kind: type) -> Any:
    if name not in data:
        raise SnapshotFormatError(f"missing field '{name}'")
    value = data[name]
    if not isinstance(value, kind) or isinstance(value, bool):
        raise SnapshotFormatError(f"field '{name}' must be {kind.__name__}")
    return value


def load(raw: bytes) -> Snapshot:
    try:
        data = json.loads(gzip.decompress(raw))
    except (OSError, EOFError, zlib.error, ValueError) as err:
        raise SnapshotFormatError(f"not a snapshot file ({err})") from err
    if not isinstance(data, dict):
        raise SnapshotFormatError("a snapshot is a JSON object")
    if data.get("snapshot_version") != SNAPSHOT_VERSION:
        raise SnapshotFormatError(
            f"snapshot_version {data.get('snapshot_version')!r} is not {SNAPSHOT_VERSION}"
        )
    campground_id = _field(data, "campground_id", int)
    origin = _field(data, "origin", str)
    source = _field(data, "source", str)
    sites_raw = _field(data, "sites", list)
    try:
        month = date.fromisoformat(f"{_field(data, 'month', str)}-01")
        taken_at = datetime.fromisoformat(_field(data, "taken_at", str))
    except ValueError as err:
        raise SnapshotFormatError(f"bad date: {err}") from err

    sites = []
    for entry in sites_raw:
        if not isinstance(entry, dict):
            raise SnapshotFormatError("a site must be an object")
        nights_raw = _field(entry, "nights", dict)
        nights = {}
        for night, status in nights_raw.items():
            if status not in STATUSES:
                raise SnapshotFormatError(f"unknown night status {status!r}")
            try:
                nights[date.fromisoformat(night)] = status
            except ValueError as err:
                raise SnapshotFormatError(f"bad night date {night!r}") from err
        sites.append(
            SiteMonth(
                campsite_id=_field(entry, "campsite_id", str),
                site=_field(entry, "site", str),
                loop=_field(entry, "loop", str),
                site_type=_field(entry, "site_type", str),
                nights=nights,
            )
        )
    try:
        return Snapshot(
            taken_at=taken_at,
            origin=origin,  # type: ignore[arg-type]
            source=source,
            month=CampgroundMonth(campground_id, month, tuple(sites)),
        )
    except ValueError as err:
        raise SnapshotFormatError(str(err)) from err
