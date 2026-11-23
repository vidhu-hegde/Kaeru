"""Plain helpers for the pages: labels, names and links. No Streamlit here, so tests are simple.

Every number shown comes from the API as it is (CLAUDE.md: numbers come only from code). These
helpers only pick words and build the Recreation.gov link from an ID.
"""

from __future__ import annotations

import csv
import os
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

CAMPGROUNDS_CSV = (
    Path(__file__).resolve().parents[2] / "data" / "clean" / "campgrounds.csv"
)

# What each trip status means to the hiker, in plain words.
STATUS_LABELS: dict[str, str] = {
    "intake": "Answering a few questions",
    "watching": "Watching for a free campsite",
    "opening_found": "Campsite found, sending your alert",
    "awaiting_booking": "Campsite found: book it on Recreation.gov",
    "reading_email": "Reading your booking email",
    "awaiting_confirmation": "Check your booking details",
    "confirmed": "Planning your trip",
    "planning": "Planning your trip",
    "safety_check": "Checking the plan for safety",
    "review": "Double-checking the plan",
    "plan_ready": "Your plan is ready",
    "hike_active": "On a hike",
    "overdue": "Overdue: your contacts will be told",
    "escalated": "Needs your decision",
    "completed": "Trip finished",
    "cancelled": "Cancelled",
}

# Statuses that pass in seconds: the page shows "working on it" and checks again.
SHORT_STATUSES = {
    "opening_found",
    "reading_email",
    "confirmed",
    "planning",
    "safety_check",
    "review",
}

FIELD_LABELS: dict[str, str] = {
    "confirmation_no": "Confirmation number",
    "campground_id": "Campground",
    "site_name": "Site",
    "arrival_date": "Arrival date",
    "departure_date": "Departure date",
    "party_size": "People in your group",
}

EXPERIENCE = {
    "rarely": "Rarely",
    "few_per_year": "A few times a year",
    "monthly": "About once a month",
    "weekly": "Every week",
}
FITNESS = {
    "beginner": "Beginner",
    "moderate": "Moderate",
    "good": "Good",
    "very_good": "Very good",
}
RELATIONSHIPS = {
    "parent": "Parent",
    "partner": "Partner",
    "sibling": "Brother or sister",
    "other_family": "Other family",
    "friend": "Friend",
    "other": "Other",
}


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status.replace("_", " ").capitalize())


@lru_cache
def campground_names() -> dict[int, str]:
    """campground_id -> "Upper Pines (Yosemite)", from Hussain's clean data."""
    try:
        with CAMPGROUNDS_CSV.open(newline="", encoding="utf-8") as f:
            return {
                int(r["campground_id"]): f"{r['name']} ({r['park']})"
                for r in csv.DictReader(f)
            }
    except (OSError, KeyError, ValueError):
        return {}


def campground_name(campground_id: Any) -> str:
    try:
        return campground_names().get(
            int(campground_id), f"Campground {int(campground_id)}"
        )
    except (TypeError, ValueError):
        return "Unknown campground"


def booking_link(campground_id: Any) -> str | None:
    """The Recreation.gov page, built by code from the numeric ID only (never from any text)."""
    try:
        cid = int(campground_id)
    except (TypeError, ValueError):
        return None
    return f"https://www.recreation.gov/camping/campgrounds/{cid}" if cid > 0 else None


def trip_title(summary: dict[str, Any]) -> str:
    return summary.get("title") or "New trip"


def nice_time(value: str | None) -> str:
    """'2026-12-04T09:15:00-08:00' -> 'Fri Dec 4, 9:15 AM' (in the park's own time)."""
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    return f"{dt:%a %b} {dt.day}, {dt:%I:%M %p}".replace(" 0", " ")


# Times the app itself records (last change, the "why" list) are stored in UTC. People read them
# in their own time: APP_TIMEZONE, Eastern by default (the class is in Ithaca). Hike times are
# different: they stay in the park's own time (nice_time).
DEFAULT_APP_TIMEZONE = "America/New_York"


def app_zone() -> ZoneInfo:
    try:
        return ZoneInfo(os.environ.get("APP_TIMEZONE") or DEFAULT_APP_TIMEZONE)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_APP_TIMEZONE)


def local_time(value: str | None) -> str:
    """'2026-11-23T21:00:00+00:00' -> 'Mon Nov 23, 4:00 PM' (in APP_TIMEZONE)."""
    if not value:
        return "-"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return value
    if dt.tzinfo is not None:
        dt = dt.astimezone(app_zone())
    return f"{dt:%a %b} {dt.day}, {dt:%I:%M %p}".replace(" 0", " ")


def nice_date(value: str | None) -> str:
    if not value:
        return "-"
    try:
        d = date.fromisoformat(value)
    except ValueError:
        return value
    return f"{d:%a %b} {d.day}, {d.year}"


def field_value(field: str, value: Any) -> str:
    if value is None:
        return "(not found)"
    if field == "campground_id":
        return campground_name(value)
    if field in ("arrival_date", "departure_date"):
        return nice_date(str(value))
    return str(value)


def open_check_in(trip: dict[str, Any]) -> dict[str, Any] | None:
    """The hike the user is on now (one at a time): pending or overdue, not checked in."""
    for check in (trip.get("check_ins") or {}).values():
        if check.get("status") in ("pending", "overdue", "escalated") and not check.get(
            "checked_in_at"
        ):
            return check
    return None


def hikes(trip: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """(hike_ref, hike) for every hike in the plan. hike_ref is '<date>|<trail_id>' like the
    Orchestrator's own `hike_refs`."""
    out = []
    for day in (trip.get("plan") or {}).get("days", []):
        for hike in day.get("hikes", []):
            out.append((f"{day['date']}|{hike['trail_id']}", hike))
    return out


def later_return(
    expected_return_iso: str, new_time: time, new_day: date | None = None
) -> str:
    """The new return time, in the same time zone as the planned one (the park's)."""
    old = datetime.fromisoformat(expected_return_iso)
    day = new_day or old.date()
    return datetime.combine(day, new_time, tzinfo=old.tzinfo).isoformat()


def mask_hint(masked: str | None) -> str:
    return f"saved: {masked}" if masked else "none saved"


_MD_SPECIAL = "\\`*_{}[]()<>#+-.!|~$@:"


def plain(text: Any) -> str:
    """Escape Markdown, so text from an email, a web page or a user shows as plain words and can
    never become a link, an image or formatting (CLAUDE.md: email and web text are data)."""
    return "".join("\\" + ch if ch in _MD_SPECIAL else ch for ch in str(text))


def nights(n: Any) -> str:
    return f"{n} night" if str(n) == "1" else f"{n} nights"


def us_phone(text: str) -> str | None:
    """'(607) 555-0123' or '6075550123' -> '+16075550123', the form the API stores (US mobile
    numbers only in v1, same rule as Intake). None when it isn't a US number."""
    digits = "".join(ch for ch in str(text) if ch.isdigit())
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) != 10 or digits[0] in "01" or digits[3] in "01":
        return None
    return "+1" + digits


@lru_cache
def campground_parks() -> dict[int, str]:
    """campground_id -> park code ('yose' or 'acad'), from Hussain's clean data."""
    try:
        with CAMPGROUNDS_CSV.open(newline="", encoding="utf-8") as f:
            return {int(r["campground_id"]): r["park_code"] for r in csv.DictReader(f)}
    except (OSError, KeyError, ValueError):
        return {}


def park_of(trip: dict[str, Any]) -> str | None:
    """Which park a trip is in, from its booking, its opening or its watch."""
    ids: list[Any] = []
    for part in ("reservation", "opening"):
        if trip.get(part):
            ids.append(trip[part].get("campground_id"))
    ids += (trip.get("watch") or {}).get("campground_ids", [])
    for cid in ids:
        try:
            park = campground_parks().get(int(cid))
        except (TypeError, ValueError):
            continue
        if park:
            return park
    return None


def park_from_title(title: str | None) -> str | None:
    """The trip list only has the trip's name ('Upper Pines, Jun 8-11'): find a campground in it."""
    if not title:
        return None
    for cid, name in campground_names().items():
        if name.split(" (")[0].lower() in title.lower():
            return campground_parks().get(cid)
    return None


# ---- the trip plan screen ------------------------------------------------------------------
# What each safety rule checks, in plain words (rule IDs from agents/safety/rules.py).
RULE_LABELS: dict[str, str] = {
    "daylight_buffer": "Back well before dark",
    "storm_window": "No storms while you're out",
    "storm_after_return": "No storms on the way back",
    "fitness_per_hike": "Each hike fits your fitness",
    "fitness_per_day": "Each day fits your fitness",
    "technical_trail": "Ladders and rungs only when dry",
    "closure": "No trail closures",
    "season": "Trail is open this month",
    "icy": "No ice next to cliff edges",
    "icy_footing": "Footing (ice)",
    "heat": "Not too hot",
    "wind": "Not too windy",
    "altitude": "Altitude",
    "tide": "Crossing at low tide",
    "data_fresh": "Weather and trail data are up to date",
}

TRAILS_CSV = CAMPGROUNDS_CSV.parent / "trails.csv"


def rule_label(rule_id: str) -> str:
    return RULE_LABELS.get(rule_id, rule_id.replace("_", " ").capitalize())


def safety_checks(safety: dict[str, Any] | None) -> list[tuple[str, bool, int]]:
    """(label, passed, times checked) per rule, in the order the Safety Checker ran them. A rule
    checked once per hike shows once: flagged if any of its checks failed."""
    out: dict[str, list[Any]] = {}
    for r in (safety or {}).get("rule_results", []):
        rid = str(r.get("rule_id", "?"))
        entry = out.setdefault(rid, [True, 0])
        entry[0] = entry[0] and bool(r.get("passed"))
        entry[1] += 1
    return [(rule_label(rid), ok, n) for rid, (ok, n) in out.items()]


def source_label(provenance: dict[str, Any] | None) -> str:
    """'mcp:hike_times (Tobler)', fetched 2026-12-01 -> 'hike_times (Tobler), Dec 1'."""
    if not provenance or not provenance.get("source"):
        return "unknown source"
    source = str(provenance["source"]).removeprefix("mcp:")
    try:
        when = datetime.fromisoformat(str(provenance.get("fetched_at")))
    except ValueError:
        return source
    return f"{source}, {when:%b} {when.day}"


@lru_cache
def trail_hazards() -> dict[str, list[str]]:
    """trail_id -> the trail's hazard notes, from Hussain's clean trails data."""
    try:
        with TRAILS_CSV.open(newline="", encoding="utf-8") as f:
            return {
                r["trail_id"]: [
                    h.strip() for h in r["hazards"].split(" | ") if h.strip()
                ]
                for r in csv.DictReader(f)
            }
    except (OSError, KeyError):
        return {}


def hazards_for(trail_id: Any) -> list[str]:
    return trail_hazards().get(str(trail_id), [])


def hike_day(hike: dict[str, Any]) -> date | None:
    """The day a hike is planned for, in the park's own time."""
    try:
        return datetime.fromisoformat(hike["start_time"]).date()
    except (KeyError, TypeError, ValueError):
        return None


def starts_today(hike: dict[str, Any], now: datetime) -> bool:
    """True when the hike is planned for today in park time (a hike only starts on its day)."""
    try:
        start = datetime.fromisoformat(hike["start_time"])
    except (KeyError, TypeError, ValueError):
        return False
    return now.astimezone(start.tzinfo).date() == start.date()
