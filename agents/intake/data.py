"""Campground facts the Intake checks read: seasons, stay limits and group size.

Everything comes from Hussain's clean tables (`data/clean/`), never hard-coded, so a data
refresh updates the checks too (agents/intake/QUESTIONS.md, "Stay limits").
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, timedelta
from functools import cache
from pathlib import Path
from typing import Literal

ROOT = Path(__file__).resolve().parents[2]
CAMPGROUNDS_CSV = ROOT / "data" / "clean" / "campgrounds.csv"
CAMPSITES_CSV = ROOT / "data" / "clean" / "campsites.csv"
# Every closure NPS has announced that hasn't ended (Hussain, #94), not only the next one.
CLOSURES_CSV = ROOT / "data" / "clean" / "campground_closures.csv"

PARK_NAMES = {"yose": "Yosemite National Park", "acad": "Acadia National Park"}
PARK_TIMEZONES = {"yose": "America/Los_Angeles", "acad": "America/New_York"}

Season = Literal["open", "closed", "unknown"]
# (starts_on, ends_on); no end date means the reopening isn't announced.
Closure = tuple[date, date | None]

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
    # Every announced closure that hasn't ended (campground_closures.csv, #94). Empty means
    # only `closed_from` / `closed_to` (the next closure, from campgrounds.csv) is known.
    closures: tuple[Closure, ...] = ()

    def all_closures(self) -> tuple[Closure, ...]:
        """Every closure we know of: the announced ones, plus the next one from
        campgrounds.csv if it isn't among them."""
        known = set(self.closures)
        if self.closed_from is not None:
            known.add((self.closed_from, self.closed_to))
        return tuple(sorted(known, key=lambda c: c[0]))

    def closure_on(self, day: date) -> Closure | None:
        """The announced closure that covers `day`, if any. One with no reopening date covers
        every day from its start (the same as the Conditions agent's `tools.closures`)."""
        for start, end in self.all_closures():
            if start <= day and (end is None or day <= end):
                return (start, end)
        return None

    def reopens_on(self, day: date) -> date | None:
        """The first day after `day` that no announced closure covers, following closures that
        run back to back. None when one of them has no reopening date: never guessed."""
        while (closure := self.closure_on(day)) is not None:
            end = closure[1]
            if end is None:
                return None
            day = end + timedelta(days=1)
        return day

    def season_on(self, day: date) -> Season:
        """Is the campground open on `day`?

        Every closure the park has announced is checked (#94), so a short storm closure before
        the winter can't make the winter look open. A long (seasonal) closure comes back every
        year, so a date one season later or after is "unknown": the park hasn't announced it.
        A short closure (a storm, repairs) is a one-off: closed on its own dates, open the rest
        of the time. A closure with no reopening date is closed from its start on, never open.

        Only the latest season decides what is "unknown": once the park has announced next
        winter, last winter (kept in the data for a year, Hussain on #108) says nothing more.
        """
        if self.closure_on(day) is not None:
            return "closed"
        seasons = [
            start
            for start, end in self.all_closures()
            if end is not None and (end - start).days + 1 >= SEASONAL_CLOSURE_DAYS
        ]
        if seasons and day >= _one_year_later(max(seasons)):
            return "unknown"  # the season after the latest one: not announced yet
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
    closures = _announced_closures()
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
                closures=closures.get(cid, ()),
            )
    return out


def _announced_closures() -> dict[int, tuple[Closure, ...]]:
    """Every announced closure per campground (campground_closures.csv, Hussain, #94). If the
    file isn't there, nothing extra is known and `closed_from` / `closed_to` are used alone."""
    if not CLOSURES_CSV.exists():
        return {}
    found: dict[int, list[Closure]] = {}
    with CLOSURES_CSV.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            start = _date(r["starts_on"])
            if start is None:
                continue
            found.setdefault(int(r["campground_id"]), []).append(
                (start, _date(r["ends_on"]))
            )
    return {cid: tuple(sorted(c, key=lambda x: x[0])) for cid, c in found.items()}


def campgrounds_in(park_code: str) -> list[Campground]:
    return [c for c in campgrounds().values() if c.park_code == park_code]
