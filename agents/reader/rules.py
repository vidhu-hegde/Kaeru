"""Backup reader: plain code rules, used when the model can't be (no API key, a wrong key, or
the model is down).

It gives the same kind of answer as the model (`Extraction`: a value and a quote per field),
and that answer goes through exactly the same code checks (checks.py). So the backup can miss
a field (then the user is asked), but anything it fills is checked like the model's answer.

The rules look for what booking emails usually say: labels ("Arrival:", "Site:",
"Occupants"), Recreation.gov reservation numbers, date ranges ("Aug 18, 2027 - Aug 20, 2027"),
and columns in a receipt. They don't understand sentences, so a booking written in the user's
own words may need more typing.
"""

from __future__ import annotations

import re
from datetime import date

from schemas.base import CAMPGROUND_NAMES

from . import checks
from .models import Extraction, Read
from .text import squash

_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_WEEKDAY = r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?"
# A date: "Thu, Jun 10, 2027" / "June 3" / "Sep 2 2027" / "06/10/2027" / "21 July 2027".
_DATE = (
    rf"(?:{_WEEKDAY}{_MON}\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s+\d{{4}})?"
    rf"|\d{{1,2}}/\d{{1,2}}/\d{{4}}"
    rf"|{_WEEKDAY}\d{{1,2}}\s+{_MON}(?:\s+\d{{4}})?)"
)
_ARRIVE = r"(?:arrival|arrive|arriving|check[- ]?in|start)(?:\s+date)?"
_DEPART = r"(?:departure|depart|departing|check[- ]?out|end)(?:\s+date)?"
_RANGE = re.compile(
    rf"(?:from\s+)?(?P<a>{_DATE})\s*(?:-|–|—|to|until|through|thru)\s*(?P<b>{_DATE})",
    re.IGNORECASE,
)
# Lines that are about the email, not the stay.
_NOT_THE_STAY = re.compile(
    r"^\s*(?:>|date:|sent:|order date|printed|on .* wrote)", re.IGNORECASE
)
_PREVIOUS = re.compile(r"\b(previous|original|old)\b[^\n]{0,20}$", re.IGNORECASE)
_CANCELLED = re.compile(
    r"\b(?:has been|was|is now|have been) cancel+ed\b|\bcancel+ation (?:confirmation|notice)\b",
    re.IGNORECASE,
)
_SITE = re.compile(
    r"\bsite\b\s*(?:#|no\.?|number)?\s*[:#]?\s*"
    r"(?P<v>[A-Za-z]{0,2}\d{1,4}[A-Za-z]?(?:\s+\d{1,3}FT)?)\b",
    re.IGNORECASE,
)
_PEOPLE_LABEL = re.compile(
    r"\b(?:number of occupants|occupants|group size|party size|number of people|guests)"
    r"\s*[:#]?\s*(?P<v>\d{1,2})\b",
    re.IGNORECASE,
)
_WORD = "|".join(checks.NUMBER_WORDS)
_PEOPLE_AFTER = re.compile(
    rf"(?<!max )(?<!up to )\b(?P<v>\d{{1,2}}|{_WORD})\s+(?:occupants|people|guests|campers|adults)\b",
    re.IGNORECASE,
)
_OF_US = re.compile(
    rf"\b(?:the\s+)?(?P<v>{_WORD}|\d{{1,2}})\s+of\s+us\b", re.IGNORECASE
)
_OTHER_CAMPGROUND = re.compile(
    r"(?P<v>[A-Z][A-Za-z']+(?: [A-Z][A-Za-z']+){0,3})"
    r"(?:(?: Campground)?, (?:Yosemite|Acadia) National Park| Campground\b)"
)
_COLUMN_LABELS = {
    "site_name": re.compile(r"^site$", re.IGNORECASE),
    "arrival_date": re.compile(rf"^{_ARRIVE}$", re.IGNORECASE),
    "departure_date": re.compile(rf"^{_DEPART}$", re.IGNORECASE),
    "party_size": re.compile(
        r"^(?:occupants|group size|party size|people)$", re.IGNORECASE
    ),
    "confirmation_no": re.compile(
        r"^(?:reservation|confirmation)\s*(?:number|#|no\.?)$", re.IGNORECASE
    ),
}


def read_by_rules(raw_text: str) -> Extraction:
    """What the rules can find in the email's plain text (agents.reader.text.email_to_text)."""
    lines = raw_text.splitlines()
    # The text to search: without lines about the email itself (sent date, print date...).
    stay = squash("\n".join(line for line in lines if not _NOT_THE_STAY.match(line)))
    whole = squash(raw_text)

    if _CANCELLED.search(whole):
        return Extraction(kind="cancellation", reservation_count=1)

    numbers = sorted(checks.reservation_numbers(raw_text))
    columns = _columns(lines)
    campground = _campground(lines)
    cg = (
        checks.campground(campground.value, campground.quote)
        if campground.value
        else None
    )
    cg_id = cg if isinstance(cg, int) else None

    arrival, departure = _dates(stay, columns)
    site = _site(stay, columns, cg_id)
    found_anything = numbers or campground.value or site.value or arrival.value
    if not found_anything:
        return Extraction(kind="not_a_booking", reservation_count=0)

    return Extraction(
        kind="booking",
        reservation_count=max(1, len(numbers)),
        campground=campground,
        confirmation_no=_confirmation(whole, numbers, columns),
        site_name=site,
        arrival_date=arrival,
        departure_date=departure,
        party_size=_people(stay, columns),
    )


def stay_dates(raw_text: str) -> set[date]:
    """Every date the email gives for a stay (not the sent, forward or print date). With two
    reservations, the Reader keeps the dates only if these are just the two it read."""
    lines = raw_text.splitlines()
    stay = squash("\n".join(line for line in lines if not _NOT_THE_STAY.match(line)))
    years = [int(y) for y in re.findall(r"\b(20\d\d)\b", stay)]
    default_year = max(set(years), key=years.count) if years else None
    found: set[date] = set()
    for m in re.finditer(_DATE, stay, re.IGNORECASE):
        if d := _parse(m.group(0), year=default_year):
            found.add(d)
    return found


# ---- one finder per field ------------------------------------------------------------------
def _campground(lines: list[str]) -> Read:
    """One of our 4 if the email names it; otherwise any other campground it names."""
    for line in lines:
        for name in CAMPGROUND_NAMES.values():
            if re.search(rf"\b{re.escape(name)}\b", line, re.IGNORECASE):
                return Read(value=name, quote=_short(line, name))
    for line in lines:
        if m := _OTHER_CAMPGROUND.search(line):
            return Read(value=m.group("v"), quote=_short(line, m.group("v")))
    return Read()


def _confirmation(whole: str, numbers: list[str], columns: dict[str, Read]) -> Read:
    if len(numbers) != 1:
        return Read()  # none, or several (then the user is asked which is theirs)
    if (col := columns.get("confirmation_no")) and col.value == numbers[0]:
        return col
    a, b = numbers[0].split("-")
    m = re.search(rf"{a}-\s?{b}", whole)
    return Read(value=numbers[0], quote=m.group(0)) if m else Read()


def _site(stay: str, columns: dict[str, Read], cg_id: int | None) -> Read:
    candidates = [
        Read(value=m.group("v"), quote=m.group(0)) for m in _SITE.finditer(stay)
    ]
    if col := columns.get("site_name"):
        candidates.insert(0, col)
    for c in candidates:  # the first one that is a real site at that campground
        if c.value and c.quote and checks.site(str(c.value), c.quote, cg_id):
            return c
    return Read()


def _dates(stay: str, columns: dict[str, Read]) -> tuple[Read, Read]:
    # 1. Labels: "Arrival: Thu, Jun 10, 2027". The last one wins (a change notice lists the
    #    previous dates first), unless it sits under "previous" or "original".
    arrive = _last_labelled(_ARRIVE, stay)
    depart = _last_labelled(_DEPART, stay)
    if arrive.value and depart.value:
        return arrive, depart
    # 2. A receipt's columns.
    if columns.get("arrival_date") and columns.get("departure_date"):
        return columns["arrival_date"], columns["departure_date"]
    # 3. A range: "Aug 18, 2027 - Aug 20, 2027", "aug 1 to aug 3 2027".
    for m in _RANGE.finditer(stay):
        b = _parse(m.group("b"))
        a = _parse(m.group("a"), year=b.year if b else None)
        if a and b:
            quote = m.group(0)
            return Read(value=a.isoformat(), quote=quote), Read(
                value=b.isoformat(), quote=quote
            )
    return arrive, depart


def _last_labelled(label: str, stay: str) -> Read:
    found = Read()
    for m in re.finditer(
        rf"\b{label}\b\s*[:#-]?\s*(?P<d>{_DATE})", stay, re.IGNORECASE
    ):
        before = stay[max(0, m.start() - 60) : m.start()]
        if _PREVIOUS.search(before):
            continue
        if d := _parse(m.group("d")):
            found = Read(value=d.isoformat(), quote=m.group(0))
    return found


def _people(stay: str, columns: dict[str, Read]) -> Read:
    if col := columns.get("party_size"):
        return col
    for pattern in (_PEOPLE_LABEL, _PEOPLE_AFTER, _OF_US):
        if m := pattern.search(stay):
            v = m.group("v").lower()
            n = checks.NUMBER_WORDS.get(v) or int(v)
            return Read(value=n, quote=m.group(0))
    return Read()  # e.g. "me + my brother": not understood, so the user is asked


# ---- helpers -------------------------------------------------------------------------------
def _parse(text: str, year: int | None = None) -> date | None:
    """A date from text. Numbers are month first (US, as Recreation.gov writes them) unless
    the first number can't be a month (21/07/2027 is 21 July)."""
    t = text.lower()
    if m := re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t):
        a, b, y = (int(x) for x in m.groups())
        month, day = (b, a) if a > 12 else (a, b)
        return _date(y, month, day)
    month_m = re.search(_MON, t)
    if not month_m:
        return None
    month = checks.MONTHS.get(month_m.group(1)) or checks.MONTHS.get(
        month_m.group(1)[:3]
    )
    numbers = [int(x) for x in re.findall(r"\d+", t)]
    days = [n for n in numbers if 1 <= n <= 31]
    years = [n for n in numbers if n >= 2000]
    y = years[0] if years else year
    if not days or y is None or month is None:
        return None
    return _date(y, month, days[0])


def _date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _short(line: str, name: str) -> str:
    """The line, or a piece of it around `name` if the line is long."""
    line = line.strip()
    if len(line) <= 200:
        return line
    i = line.lower().index(name.lower())
    return line[max(0, i - 60) : i + len(name) + 60].strip()


def _columns(lines: list[str]) -> dict[str, Read]:
    """Values under column headers, as in a PDF receipt:

        Facility Name           Site        Arrival       Departure
        Blackwoods Campground   B010 20FT   10/01/2027    10/03/2027

    A header row has at least two cells separated by 2+ spaces; a value is the text in the next
    non-empty line under the header cell."""
    out: dict[str, Read] = {}
    for i, line in enumerate(lines):
        cells = [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", line)]
        if len(cells) < 2 or not re.search(r"\S {2,}\S", line):
            continue
        below = next((ln for ln in lines[i + 1 : i + 3] if ln.strip()), None)
        if below is None:
            continue
        for k, (start, header) in enumerate(cells):
            field = next(
                (f for f, p in _COLUMN_LABELS.items() if p.match(header)), None
            )
            if field is None or field in out:
                continue
            end = cells[k + 1][0] if k + 1 < len(cells) else len(below)
            value = below[start:end].strip()
            if not value:
                continue
            quote = f"{line}\n{below}"
            if field in ("arrival_date", "departure_date"):
                d = _parse(value)
                if d is None:
                    continue
                out[field] = Read(value=d.isoformat(), quote=quote)
            elif field == "party_size":
                if value.isdigit():
                    out[field] = Read(value=int(value), quote=quote)
            else:
                out[field] = Read(value=value, quote=quote)
    return out
