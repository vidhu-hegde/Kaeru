"""Campsite facts (type, loop, size, equipment) from Hussain's data/clean/campsites.csv.

The availability answer says which nights are free; this table says what the site is, which is
what a Watch's filters are about. Blank numbers stay None ("we do not know"), never 0.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "data" / "clean" / "campsites.csv"


@dataclass(frozen=True)
class CampsiteInfo:
    campsite_id: str
    campground_id: int
    site_name: str
    loop: str
    site_type: str
    accessible: bool | None  # None = unknown
    max_people: int | None
    min_people: int | None
    max_vehicle_length_ft: int | None
    equipment: tuple[str, ...]  # exactly as written in the csv, split on ";"


def _int(text: str) -> int | None:
    text = text.strip()
    return int(text) if text else None


def _bool(text: str) -> bool | None:
    return {"true": True, "false": False}.get(text.strip().lower())


def load_campsites(path: Path = DEFAULT_PATH) -> dict[str, CampsiteInfo]:
    """campsite_id -> facts. A missing file or a repeated ID is an error, never a silent gap."""
    table: dict[str, CampsiteInfo] = {}
    with Path(path).open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            campsite_id = row["campsite_id"].strip()
            if campsite_id in table:
                raise ValueError(f"campsite {campsite_id} appears twice in {path}")
            table[campsite_id] = CampsiteInfo(
                campsite_id=campsite_id,
                campground_id=int(row["campground_id"]),
                site_name=row["site_name"].strip(),
                loop=row["loop"].strip(),
                site_type=row["site_type"].strip(),
                accessible=_bool(row["accessible"]),
                max_people=_int(row["max_people"]),
                min_people=_int(row["min_people"]),
                max_vehicle_length_ft=_int(row["max_vehicle_length_ft"]),
                equipment=tuple(
                    part.strip()
                    for part in row["allowed_equipment"].split(";")
                    if part.strip()
                ),
            )
    return table
