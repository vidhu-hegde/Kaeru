"""Checks that the booking-email test set and its answers are consistent.

This does not test the Confirmation Reader. It makes sure the answers we score the Reader
against are themselves correct: every email exists, every answer is a valid Reservation
value, and every confirmation number and site name really appears in its email.

Standard library only. Run from the repo root:
    python -m unittest tests/sahana/test_booking_email_answers.py -v
"""

from __future__ import annotations

import csv
import html
import json
import re
import unittest
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
EMAIL_DIR = Path(__file__).resolve().parent / "fixtures" / "booking_emails"
ANSWERS = EMAIL_DIR / "answers.json"
CAMPSITES_CSV = ROOT / "data" / "clean" / "campsites.csv"

# Must match schemas/reservation.py CONFIRMABLE_FIELDS and schemas/base.py CampgroundId.
FIELDS = (
    "confirmation_no",
    "campground_id",
    "site_name",
    "arrival_date",
    "departure_date",
    "party_size",
)
CAMPGROUND_IDS = {232447, 232449, 232508, 234674}
OUTCOMES = {"reservation", "ask_user", "not_a_reservation", "unsupported_campground"}
NOT_EMAIL_FILES = {"answers.json", "README.md"}
MAX_NIGHTS = 4  # proposal: trips of 1 to 4 nights
MAX_PARTY = 6  # every regular site in our 4 campgrounds holds 6 (campsites.csv, Nov 10)


def load_answers() -> dict[str, Any]:
    return json.loads(ANSWERS.read_text(encoding="utf-8"))


def squashed_text(path: Path) -> str:
    """Email text with HTML removed and all whitespace dropped, lowercased.

    Dropping whitespace lets values that were split across lines (e.g. the phone
    copy-paste sample) still be found.
    """
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return re.sub(r"\s+", "", text).lower()


class BookingEmailAnswersTest(unittest.TestCase):
    answers: dict[str, Any]
    emails: list[dict[str, Any]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.answers = load_answers()
        cls.emails = cls.answers["emails"]

    def test_fields_match_reservation_format(self) -> None:
        self.assertEqual(tuple(self.answers["fields"]), FIELDS)

    def test_there_are_15_emails_with_unique_ids(self) -> None:
        ids = [e["id"] for e in self.emails]
        self.assertEqual(len(ids), 15)
        self.assertEqual(len(set(ids)), 15)

    def test_every_listed_file_exists_and_matches_its_id(self) -> None:
        for e in self.emails:
            with self.subTest(email=e["id"]):
                self.assertTrue((EMAIL_DIR / e["file"]).is_file(), e["file"])
                self.assertTrue(e["file"].startswith(e["id"] + "_"))

    def test_every_email_file_has_an_answer(self) -> None:
        on_disk = {p.name for p in EMAIL_DIR.iterdir() if p.is_file()} - NOT_EMAIL_FILES
        listed = {e["file"] for e in self.emails}
        self.assertEqual(on_disk, listed)

    def test_outcome_matches_expected_and_ask_user_fields(self) -> None:
        for e in self.emails:
            with self.subTest(email=e["id"]):
                outcome = e["outcome"]
                self.assertIn(outcome, OUTCOMES)
                expected = e["expected"]
                if outcome in {"not_a_reservation", "unsupported_campground"}:
                    self.assertIsNone(expected)
                    self.assertEqual(e["ask_user_fields"], [])
                    continue
                self.assertEqual(tuple(expected), FIELDS)
                empty = {f for f in FIELDS if expected[f] is None}
                self.assertEqual(empty, set(e["ask_user_fields"]))
                if outcome == "reservation":
                    self.assertEqual(empty, set())
                else:
                    self.assertNotEqual(empty, set())

    def test_values_are_valid_reservation_values(self) -> None:
        for e in self.with_fields():
            x = e["expected"]
            with self.subTest(email=e["id"]):
                self.assertIn(x["campground_id"], CAMPGROUND_IDS)
                arrive = date.fromisoformat(x["arrival_date"])
                leave = date.fromisoformat(x["departure_date"])
                self.assertTrue(1 <= (leave - arrive).days <= MAX_NIGHTS)
                if x["party_size"] is not None:
                    self.assertIsInstance(x["party_size"], int)
                    self.assertTrue(1 <= x["party_size"] <= MAX_PARTY)

    def test_confirmation_and_site_appear_in_the_email(self) -> None:
        for e in self.with_fields():
            text = squashed_text(EMAIL_DIR / e["file"])
            for field in ("confirmation_no", "site_name"):
                value = e["expected"][field]
                if value is None:
                    continue
                with self.subTest(email=e["id"], field=field):
                    self.assertIn(re.sub(r"\s+", "", value).lower(), text)

    def test_all_four_campgrounds_are_covered(self) -> None:
        used = {e["expected"]["campground_id"] for e in self.with_fields()}
        self.assertEqual(used, CAMPGROUND_IDS)

    def test_site_names_exist_in_campground_data(self) -> None:
        if not CAMPSITES_CSV.is_file():
            self.skipTest("data/clean/campsites.csv not on this branch yet")
        with CAMPSITES_CSV.open(encoding="utf-8", newline="") as f:
            sites = {
                (int(r["campground_id"]), r["site_name"]) for r in csv.DictReader(f)
            }
        for e in self.with_fields():
            x = e["expected"]
            if x["site_name"] is None:
                continue
            with self.subTest(email=e["id"]):
                self.assertIn((x["campground_id"], x["site_name"]), sites)

    def with_fields(self) -> list[dict[str, Any]]:
        return [e for e in self.emails if e["expected"] is not None]


if __name__ == "__main__":
    unittest.main()
