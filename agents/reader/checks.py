"""Code checks for every value the LLM read (CLAUDE.md: never guess; numbers come from code).

Each check gets the LLM's value and the quote it gave, and returns the checked value or None.
None means "not sure": the field is left out and the user is asked for it. The quote has
already been found in the email (text.found_in) before these run.
"""

from __future__ import annotations

import csv
import re
from datetime import date
from functools import cache
from pathlib import Path

from schemas.base import CAMPGROUND_NAMES

from .text import squash

ROOT = Path(__file__).resolve().parents[2]
CAMPSITES_CSV = ROOT / "data" / "clean" / "campsites.csv"

# Recreation.gov reservation numbers look like 0461928374-1 (10 digits, a dash, a number).
# An order number (1000384729) or a receipt number (RCPT-55120) doesn't fit.
RESERVATION_NO = re.compile(r"^\d{10}-\d{1,2}$")
_RESERVATION_IN_TEXT = re.compile(r"(?<!\d)(\d{10})-\s?(\d{1,2})(?!\d)")

MONTHS = {
    name: i
    for i, names in enumerate(
        (
            ("jan", "january"),
            ("feb", "february"),
            ("mar", "march"),
            ("apr", "april"),
            ("may",),
            ("jun", "june"),
            ("jul", "july"),
            ("aug", "august"),
            ("sep", "sept", "september"),
            ("oct", "october"),
            ("nov", "november"),
            ("dec", "december"),
        ),
        start=1,
    )
    for name in names
}
_MONTH_WORD = re.compile(
    r"\b(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\b"
)
NUMBER_WORDS = {
    word: i
    for i, word in enumerate(
        [
            "one",
            "two",
            "three",
            "four",
            "five",
            "six",
            "seven",
            "eight",
            "nine",
            "ten",
            "eleven",
            "twelve",
        ],
        start=1,
    )
}
_NUMBER_WORD = re.compile(r"\b(" + "|".join(NUMBER_WORDS) + r")\b")
_NOT_PEOPLE = re.compile(r"\b(nights?|vehicles?|cars?|days?)\b")
_PEOPLE = re.compile(
    r"\b(occupants?|people|persons?|guests?|group|party|campers?|adults?|kids?|children|"
    r"us|me|we)\b"
)


# ---- data ----------------------------------------------------------------------------------
@cache
def _sites() -> dict[int, dict[str, int]]:
    """campground_id -> {site name as written in the data: max people (0 if unknown)}."""
    out: dict[int, dict[str, int]] = {}
    if not CAMPSITES_CSV.exists():
        return out
    with CAMPSITES_CSV.open(encoding="utf-8") as f:
        for row in csv.DictReader(f):
            cg = int(row["campground_id"])
            people = int(row["max_people"]) if row["max_people"].strip() else 0
            out.setdefault(cg, {})[row["site_name"].strip()] = people
    return out


def refresh() -> None:
    """Read campsites.csv again (after the weekly data refresh)."""
    _sites.cache_clear()


# ---- one check per field -------------------------------------------------------------------
def confirmation_no(value: str, quote: str) -> str | None:
    """A Recreation.gov reservation number that is really in the quote. A number split across
    two lines (`0882047713-` / `1`) is fine: spaces and line breaks are ignored."""
    v = re.sub(r"\s+", "", value).lstrip("#")
    if not RESERVATION_NO.match(v):
        return None
    return v if v in re.sub(r"\s+", "", quote) else None


def reservation_numbers(text: str) -> set[str]:
    """Every different reservation number in the email (more than one: ask which is theirs)."""
    return {f"{a}-{b}" for a, b in _RESERVATION_IN_TEXT.findall(squash(text))}


def campground(name: str, quote: str) -> int | None | str:
    """The campground ID when the name is one of our 4 and is in the quote. "other" when it is
    some other campground (e.g. Lower Pines): never mapped to the nearest of ours."""
    lowered = squash(name).lower()
    in_quote = squash(quote).lower()
    matches = [
        cg_id
        for cg_id, ours in CAMPGROUND_NAMES.items()
        if ours.lower() in lowered and ours.lower() in in_quote
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches and lowered and lowered in in_quote:
        return "other"
    return None


def campgrounds_named(text: str) -> set[int]:
    """Our campgrounds that the email names anywhere."""
    return {
        cg_id
        for cg_id, name in CAMPGROUND_NAMES.items()
        if re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE)
    }


def site(value: str, quote: str, campground_id: int | None) -> str | None:
    """A site that is in the quote and exists at that campground in campsites.csv. The name is
    returned as the data writes it ("011" keeps its zero; "B010 20FT" keeps its suffix)."""
    if campground_id is None:
        return None
    v = squash(value)
    # A whole word of the quote: "18" is not read from "Site: 180".
    alone = rf"(?<![A-Za-z0-9]){re.escape(v)}(?![A-Za-z0-9])"
    if not v or not re.search(alone, squash(quote), re.IGNORECASE):
        return None
    by_name = {name.lower(): name for name in _sites().get(campground_id, {})}
    return by_name.get(v.lower())


def a_date(value: str, quote: str, text: str) -> date | None:
    """A date the quote really says. The day must be in the quote, and so must the month
    (as a number or a name). If the quote has a year it must match; if not (e.g. "aug 1 to aug
    3 2027" for the arrival), the year must be somewhere in the email.

    Whether 07/06 is July 6 or June 7 is the LLM's call; the user confirms it next to the email
    text. Code only makes sure the date is one the quote can mean."""
    try:
        d = date.fromisoformat(value.strip())
    except ValueError:
        return None
    lowered = squash(quote).lower()
    numbers = {int(n) for n in re.findall(r"\d+", lowered)}
    months = {MONTHS[m] for m in _MONTH_WORD.findall(lowered)}
    if d.day not in numbers or (d.month not in numbers and d.month not in months):
        return None
    years = {n for n in numbers if 2000 <= n <= 2100}
    if years:
        return d if d.year in years else None
    return d if str(d.year) in text else None


def party_size(value: str, quote: str) -> int | None:
    """A number of people the quote supports. If the quote has numbers ("Occupants: 4") or
    number words ("the three of us"), the value must be one of them. A quote with neither
    ("me + my brother") is accepted as read: the user confirms it next to the quote."""
    try:
        n = int(str(value).strip())
    except ValueError:
        return None
    if n < 1:
        return None
    lowered = squash(quote).lower()
    # "Nights: 3" or "2 vehicles" is not a number of people (answers.json email 10).
    if _NOT_PEOPLE.search(lowered) and not _PEOPLE.search(lowered):
        return None
    said = {int(x) for x in re.findall(r"\d+", lowered) if int(x) < 100}
    said |= {NUMBER_WORDS[w] for w in _NUMBER_WORD.findall(lowered)}
    if said and n not in said:
        return None
    return n


def fits_site(people: int, campground_id: int | None, site_name: str | None) -> bool:
    """No more people than the site allows (campsites.csv `max_people`)."""
    if campground_id is None or site_name is None:
        return True
    limit = _sites().get(campground_id, {}).get(site_name, 0)
    return limit == 0 or people <= limit
