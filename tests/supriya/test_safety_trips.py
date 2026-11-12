"""Checks that the 40 safety test trips (eval/safety_trips/trips.json) are consistent.

These tests check the test SET, not the Safety Checker: every trip is well formed, the answers
agree with themselves, and every safety rule is tested. Offline, no packages beyond pytest.
"""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
TRIPS_FILE = ROOT / "eval" / "safety_trips" / "trips.json"
TRAILS_FILE = ROOT / "data" / "clean" / "trails.csv"

# The rule IDs in agents/safety/RULES.md.
RULE_IDS = {
    "daylight_buffer",
    "storm_window",
    "fitness_per_hike",
    "fitness_per_day",
    "technical_trail",
    "closure",
    "season",
    "icy",
    "heat",
    "wind",
    "altitude",
    "tide",
    "data_fresh",
}
FITNESS = {"beginner", "moderate", "good", "very_good"}
EXPERIENCE = {"rarely", "few_per_year", "monthly", "weekly"}

TRIPS: list[dict] = json.loads(TRIPS_FILE.read_text(encoding="utf-8"))["trips"]


def _aware(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None, f"{value} has no time zone"
    return parsed


def test_forty_trips_with_unique_ids() -> None:
    ids = [t["id"] for t in TRIPS]
    assert len(ids) == 40
    assert len(set(ids)) == 40


def test_enough_safe_and_unsafe_trips() -> None:
    counts = Counter(t["expected_status"] for t in TRIPS)
    # At least 16 of each, so "no more than 10% wrongly blocked" and "at least 90% caught"
    # are measured on a real sample.
    assert counts["pass"] >= 16
    assert counts["flag"] >= 16


def test_status_matches_flags() -> None:
    for t in TRIPS:
        tid, flags, status = t["id"], t["expected_flags"], t["expected_status"]
        assert status == ("flag" if flags else "pass"), tid
        assert flags == sorted(set(flags)), tid
        assert tid.startswith("S" if status == "pass" else "U"), tid
        assert t["why"].strip(), tid


def test_flags_are_known_rules_and_every_rule_is_tested() -> None:
    used = Counter(f for t in TRIPS for f in t["expected_flags"])
    assert set(used) <= RULE_IDS, set(used) - RULE_IDS
    assert set(used) == RULE_IDS, f"rules with no unsafe trip: {RULE_IDS - set(used)}"


def test_at_least_one_trip_breaks_two_rules() -> None:
    assert any(len(t["expected_flags"]) >= 2 for t in TRIPS)


def test_profiles_are_valid() -> None:
    for t in TRIPS:
        p = t["profile"]
        assert p["fitness_level"] in FITNESS, t["id"]
        assert p["experience"] in EXPERIENCE, t["id"]
        assert p["recent_longest_miles"] in (None, 2, 5, 8, 12), t["id"]
        assert p["recent_climb_ft"] in (None, 300, 800, 2000, 3000), t["id"]


@pytest.mark.parametrize("trip", TRIPS, ids=lambda t: t["id"])
def test_days_and_hikes_are_well_formed(trip: dict) -> None:
    check = _aware(trip["check_time"])
    assert trip["days"], "a trip needs at least one day"
    for d in trip["days"]:
        c = d["conditions"]
        day = date.fromisoformat(d["date"])
        assert c["park_code"] in ("yose", "acad")
        assert c["temp_low_f"] <= c["temp_high_f"]
        assert 0 <= c["precip_chance_pct"] <= 100
        assert c["wind_mph"] >= 0
        sunrise, sunset = _aware(c["sunrise"]), _aware(c["sunset"])
        assert sunrise.date() == day and sunrise < sunset
        assert _aware(c["fetched_at"]) <= check, "data can't be fetched after the check"
        assert 1 <= len(d["hikes"]) <= 3, "HikePlan allows 1 to 3 hikes per day"
        for h in d["hikes"]:
            assert h["trail_id"].startswith(c["park_code"] + "-")
            start, back = _aware(h["start_time"]), _aware(h["expected_return"])
            assert start.date() == day
            assert (back - start).total_seconds() == h["est_duration_minutes"] * 60


def test_trail_ids_exist() -> None:
    if not TRAILS_FILE.exists():
        pytest.skip("data/clean/trails.csv not on this branch yet (Hussain's PR #7)")
    with TRAILS_FILE.open(encoding="utf-8") as f:
        known = {row["trail_id"] for row in csv.DictReader(f)}
    used = {h["trail_id"] for t in TRIPS for d in t["days"] for h in d["hikes"]}
    assert used <= known, used - known
