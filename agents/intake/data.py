"""Campground facts the Intake checks read: seasons, stay limits and group size.

Everything comes from Hussain's clean tables (`data/clean/`), never hard-coded, so a data
refresh updates the checks too (agents/intake/QUESTIONS.md, "Stay limits").
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from functools import cache
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
CAMPGROUNDS_CSV = ROOT / "data" / "clean" / "campgrounds.csv"
CAMPSITES_CSV = ROOT / "data" / "clean" / "campsites.csv"

PARK_NAMES = {"yose": "Yosemite National Park", "acad": "Acadia National Park"}
PARK_TIMEZONES = {"yose": "America/Los_Angeles", "acad": "America/New_York"}

Season = Literal["open", "closed", "unknown"]

# A closure this long or longer is a season (winter) that comes back every year; anything
# shorter is a one-off. The winter closures are 5-7 months; storm closures are a few days.
SEASONAL_CLOSURE_DAYS = 30


@dataclass(frozen=True)
class Campground:
    campground_id: int
    name: str
    park_code: str
    closed_from: date | None
    closed_to: date | None
    peak_nights: int
    peak_start: date | None
    peak_end: date | None
    peak_scope: str
    year_nights: int
    max_people: int

    def season_on(self, day: date) -> Season:
        """Is the campground open on `day`?

        `closed_from` / `closed_to` hold only the NEXT closure the park has announced. A long
        (seasonal) closure comes back every year, so a date in the same part of the year one
        season later is "unknown": the park hasn't announced it. A short closure (a storm,
        repairs) is a one-off: closed on its own dates, open the rest of the time. A closure
        with no reopening date announced is closed from its start on, never open (the same as
        the Conditions agent's `tools.closures`).
        """
        if self.closed_from is None:
            return "open"  # no closure announced
        if self.closed_to is None:  # reopening not announced
            return "closed" if day >= self.closed_from else "open"
        if self.closed_from <= day <= self.closed_to:
            return "closed"
        if (self.closed_to - self.closed_from).days + 1 < SEASONAL_CLOSURE_DAYS:
            return "open"  # one-off closure (Upper Pines storm, Nov 18-20, 2026)
        next_from = _one_year_later(self.closed_from)
        next_to = _one_year_later(self.closed_to)
        if next_from <= day <= next_to:
            return "unknown"
        if day > next_to:
            return "unknown"  # two seasons out: nothing is known
        return "open"

    def in_peak(self, day: date) -> bool | None:
        """True or False when the data covers that year; None when it doesn't.

        `stay_limit_peak_start` / `_end` are only worked out for one year at a time (2027
        now), so a date in another year can't be answered. Callers treat None as possibly
        peak, the cautious side (Hussain, #29). The weekly data refresh moves the year on.
        """
        if self.peak_start is None or self.peak_end is None:
            return False
        if not self.peak_start.year <= day.year <= self.peak_end.year:
            return None
        return self.peak_start <= day <= self.peak_end


def _one_year_later(d: date) -> date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + 1, day=28)


def _date(text: str) -> date | None:
    return date.fromisoformat(text) if text.strip() else None


def refresh() -> None:
    """Re-read the tables after the weekly data refresh (they're cached for speed)."""
    campgrounds.cache_clear()


@cache
def campgrounds() -> dict[int, Campground]:
    max_people: dict[int, int] = {}
    with CAMPSITES_CSV.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            if r["reservable"] != "True" or r["site_type"] == "MANAGEMENT":
                continue
            if "GROUP" in r["site_type"] or not r["max_people"]:
                continue  # group sites are never watched
            cid = int(r["campground_id"])
            max_people[cid] = max(max_people.get(cid, 0), int(r["max_people"]))
    out: dict[int, Campground] = {}
    with CAMPGROUNDS_CSV.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            cid = int(r["campground_id"])
            out[cid] = Campground(
                campground_id=cid,
                name=r["name"],
                park_code=r["park_code"],
                closed_from=_date(r["closed_from"]),
                closed_to=_date(r["closed_to"]),
                peak_nights=int(r["stay_limit_peak_nights"]),
                peak_start=_date(r["stay_limit_peak_start"]),
                peak_end=_date(r["stay_limit_peak_end"]),
                peak_scope=r["stay_limit_peak_scope_code"],
                year_nights=int(r["stay_limit_year_nights"]),
                max_people=max_people.get(cid, 0),
            )
    return out


def campgrounds_in(park_code: str) -> list[Campground]:
    return [c for c in campgrounds().values() if c.park_code == park_code]
