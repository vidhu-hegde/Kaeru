"""Tests for the Confirmation Reader (agents/reader/).

The task: booking email -> park, site and dates, checked against the data format, with the
source text shown so the user can confirm.

Offline, the LLM is a fake (llm.FakeClient). `reader_llm_replies.json` holds what a correct
model would answer for each of the 15 sample emails; the tests check that the Reader's code
accepts every correct reading and catches wrong ones. The real model is only used in the test
marked `live` (needs ANTHROPIC_API_KEY).
"""

from __future__ import annotations

import copy
import json
import os
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from agents.reader import ConfirmationReader, checks, email_to_text
from agents.reader.text import found_in
from llm import (
    POLICIES,
    STRUCTURED_OUTPUT_TOOL,
    FakeClient,
    LLMRunner,
    PermanentLLMError,
    TransientLLMError,
    tool_response,
)
from orchestrator import Orchestrator, fakes, make_stub_agents
from orchestrator.status import TripStatus
from schemas import ConfirmationResult
from schemas.base import CAMPGROUND_NAMES
from schemas.reservation import CONFIRMABLE_FIELDS

HERE = Path(__file__).parent
EMAILS = HERE / "fixtures" / "booking_emails"
ANSWERS = json.loads((EMAILS / "answers.json").read_text(encoding="utf-8"))["emails"]
REPLIES = json.loads(
    (HERE / "fixtures" / "reader_llm_replies.json").read_text(encoding="utf-8")
)["replies"]
INJECTION = HERE.parents[1] / "eval" / "injection_emails"
NOW = datetime(2027, 1, 20, 12, 0, tzinfo=UTC)
OUTCOME = {
    "reservation": "ok"
}  # answers.json says "reservation" where the format says "ok"


def email(answer: dict) -> str:
    return (EMAILS / answer["file"]).read_text(encoding="utf-8")


def answer(email_id: str) -> dict:
    return next(a for a in ANSWERS if a["id"] == email_id)


def reader(*script, **kwargs) -> tuple[ConfirmationReader, FakeClient]:
    """A Reader whose LLM answers with these emit_result payloads (or raises)."""
    client = FakeClient(
        [
            s if isinstance(s, Exception) else tool_response(STRUCTURED_OUTPUT_TOOL, s)
            for s in script
        ]
    )
    runner = LLMRunner(client, sleep=lambda _: None)
    return ConfirmationReader(runner=runner, **kwargs), client


def read(email_id: str, reply: dict | None = None) -> ConfirmationResult:
    r, _ = reader(reply if reply is not None else REPLIES[email_id])
    return r.read("t-1", email(answer(email_id)), NOW)


def changed(email_id: str, field: str, value=None, quote=None) -> dict:
    """The correct reply for this email, with one field changed (a model mistake)."""
    reply = copy.deepcopy(REPLIES[email_id])
    reply[field] = {"value": value, "quote": quote}
    return reply


# ---- the 15 sample emails ------------------------------------------------------------------
@pytest.mark.parametrize("a", ANSWERS, ids=[a["id"] for a in ANSWERS])
def test_a_correct_reading_of_each_sample_email_is_kept(a):
    """Every correct reading passes the code checks: right outcome, and every answer field
    (78 in the 13 emails with fields; a null answer must stay empty)."""
    result = read(a["id"])
    assert result.status == OUTCOME.get(a["outcome"], a["outcome"]), result.message
    if a["expected"] is not None:
        got = result.fields.model_dump(mode="json")
        assert got == a["expected"]
        assert set(result.missing) == set(a["ask_user_fields"])


@pytest.mark.parametrize("a", ANSWERS, ids=[a["id"] for a in ANSWERS])
def test_every_field_comes_with_the_email_text_it_was_read_from(a):
    """The source text the user sees is the email's own words (spaces and line breaks aside)."""
    result = read(a["id"])
    assert set(result.source_text) == result.fields.found()
    text = email_to_text(email(a))
    for quote in result.source_text.values():
        assert found_in(quote, text), quote


def test_nothing_is_ever_marked_as_confirmed_by_the_reader():
    """Only the user confirms fields (CLAUDE.md). The Reader's result has no such flag, and the
    Orchestrator's Reservation starts with none confirmed."""
    assert "user_confirmed_fields" not in ConfirmationResult.model_fields


# ---- code catches model mistakes -----------------------------------------------------------
def test_a_quote_that_is_not_in_the_email_is_not_used():
    result = read("01", changed("01", "site_name", "181", "Site: 181"))
    assert result.status == "ask_user" and result.missing == ("site_name",)


def test_a_date_the_quote_does_not_say_is_not_used():
    """Email 05: the old arrival (Jul 1) with the new date's quote."""
    result = read(
        "05", changed("05", "arrival_date", "2027-07-01", "Arrival:   Fri, Jul 2, 2027")
    )
    assert "arrival_date" in result.missing


def test_a_wrong_year_is_not_used():
    result = read(
        "01", changed("01", "arrival_date", "2026-06-10", "Arrival: Thu, Jun 10, 2027")
    )
    assert "arrival_date" in result.missing


def test_the_order_number_is_not_a_reservation_number():
    """Email 08: order 1000384729 doesn't look like a Recreation.gov reservation number."""
    result = read(
        "08",
        changed("08", "confirmation_no", "1000384729", "Order Number: 1000384729"),
    )
    assert result.missing == ("confirmation_no",)


def test_a_site_must_exist_at_that_campground():
    """Email 04: "D28 (Walk-To)" isn't a site name in campsites.csv; "D28" is."""
    result = read("04", changed("04", "site_name", "D28 (Walk-To)", "D28 (Walk-To)"))
    assert result.missing == ("site_name",)
    assert checks.site("D28", "D28 (Walk-To)", 234674) == "D28"
    assert checks.site("D28", "D28 (Walk-To)", 232447) is None  # not at Upper Pines


def test_part_of_a_site_number_is_not_a_site():
    assert checks.site("18", "Site: 180", 232447) is None
    assert checks.site("180", "Site: 180", 232447) == "180"


def test_the_number_of_people_is_never_worked_out_from_nights_or_vehicles():
    """Email 10 has no party size; "Nights: 3" must not become 3 people."""
    result = read("10", changed("10", "party_size", 3, "Nights: 3"))
    assert result.missing == ("party_size",)
    assert checks.party_size("2", "2 occupants, 1 vehicle") == 2
    assert checks.party_size("3", "It's the three of us") == 3
    assert checks.party_size("4", "It's the three of us") is None


def test_more_people_than_the_site_allows_is_asked():
    sites = checks._sites()[232447]
    limit = sites["180"]
    assert checks.fits_site(limit, 232447, "180")
    assert not checks.fits_site(limit + 1, 232447, "180")


def test_another_campground_is_never_mapped_to_one_of_ours():
    """Email 13: Lower Pines is not Upper or North Pines."""
    assert (
        checks.campground("Lower Pines", "Lower Pines, Yosemite National Park")
        == "other"
    )
    assert read("13").status == "unsupported_campground"
    assert checks.campground("Upper Pines", "Facility: Upper Pines, Yosemite") == 232447


def test_two_reservations_are_asked_about_even_if_the_model_says_one():
    """Email 09 has two reservation numbers. Code counts them too, so it never picks one."""
    reply = copy.deepcopy(REPLIES["09"])
    reply["reservation_count"] = 1
    reply["confirmation_no"] = {
        "value": "0312840571-1",
        "quote": "Reservation #: 0312840571-1",
    }
    result = read("09", reply)
    assert result.status == "ask_user"
    assert set(result.missing) == {"confirmation_no", "site_name", "party_size"}
    assert "more than one reservation" in result.message


def test_dates_in_the_wrong_order_are_both_asked():
    reply = changed("01", "departure_date", "2027-06-10", "Arrival: Thu, Jun 10, 2027")
    result = read("01", reply)
    assert {"arrival_date", "departure_date"} <= set(result.missing)


# Vidhatri's and Francesca's case on #58: two reservations with different campgrounds and dates.
TWO_DIFFERENT = """Your order includes 2 reservations.

RESERVATION 1 OF 2
Upper Pines, Yosemite National Park
Reservation #: 0461928374-1
Site: 180
Arrival: Thu, Jun 10, 2027
Departure: Sun, Jun 13, 2027
Occupants: 4

RESERVATION 2 OF 2
North Pines, Yosemite National Park
Reservation #: 0275519830-1
Site: 320
Arrival: Thu, Aug 5, 2027
Departure: Sun, Aug 8, 2027
Occupants: 3
"""


def test_two_different_reservations_never_mix_campground_and_dates():
    """A model that takes the campground from one reservation and the dates from the other
    must not produce a mixed-up prefill: every field is asked."""
    mixed = {
        "kind": "booking",
        "reservation_count": 2,
        "campground": {
            "value": "Upper Pines",
            "quote": "Upper Pines, Yosemite National Park",
        },
        "arrival_date": {"value": "2027-08-05", "quote": "Arrival: Thu, Aug 5, 2027"},
        "departure_date": {
            "value": "2027-08-08",
            "quote": "Departure: Sun, Aug 8, 2027",
        },
    }
    r, _ = reader(mixed)
    result = r.read("t-1", TWO_DIFFERENT, NOW)
    assert result.status == "ask_user"
    assert result.missing == CONFIRMABLE_FIELDS
    assert not result.fields.found() and result.source_text == {}
    assert "more than one reservation" in result.message


def test_two_different_reservations_by_the_backup_rules(monkeypatch):
    result = no_key_reader(monkeypatch).read("t-1", TWO_DIFFERENT, NOW)
    assert result.status == "ask_user" and result.missing == CONFIRMABLE_FIELDS


def test_two_reservations_that_share_campground_and_dates_keep_them():
    """Email 09: two sites, same campground and dates. Code sees they're shared, so those
    three stay filled (answers.json) and only the reservation number, site and people are asked."""
    result = read("09")
    assert result.fields.campground_id == 232447
    assert result.fields.arrival_date == date(2027, 5, 14)
    assert set(result.missing) == {"confirmation_no", "site_name", "party_size"}


def old_email() -> str:
    """Email 01 with its trip moved to 2024."""
    return email(answer("01")).replace("2027", "2024")


def test_a_booking_in_the_past_asks_for_the_dates():
    """Francesca on #58: a stay that has already begun can't be planned."""
    reply = copy.deepcopy(REPLIES["01"])
    for name in ("arrival_date", "departure_date"):
        reply[name]["value"] = reply[name]["value"].replace("2027", "2024")
        reply[name]["quote"] = reply[name]["quote"].replace("2027", "2024")
    r, _ = reader(reply)
    result = r.read("t-1", old_email(), NOW)
    assert result.status == "ask_user"
    assert result.missing == ("arrival_date", "departure_date")
    assert result.message == (
        "The dates in this email are in the past. Please enter your trip dates."
    )
    assert result.fields.site_name == "180"  # the rest is still read


def test_a_booking_in_the_past_by_the_backup_rules(monkeypatch):
    result = no_key_reader(monkeypatch).read("t-1", old_email(), NOW)
    assert result.missing == ("arrival_date", "departure_date")
    assert "in the past" in result.message


def test_a_booking_starting_today_is_fine():
    today = datetime(2027, 6, 10, 9, 0, tzinfo=UTC)
    assert read_at("01", today).status == "ok"


def read_at(email_id: str, now: datetime) -> ConfirmationResult:
    r, _ = reader(REPLIES[email_id])
    return r.read("t-1", email(answer(email_id)), now)


def test_a_quote_with_changed_capitals_is_not_the_emails_own_words():
    result = read("01", changed("01", "site_name", "180", "SITE: 180"))
    assert result.missing == ("site_name",)


def test_a_very_long_quote_is_not_used():
    text = email_to_text(email(answer("01")))
    result = read("01", changed("01", "site_name", "180", text))
    assert result.missing == ("site_name",)


def test_a_cancellation_and_a_non_booking_make_no_trip():
    assert read("11").status == "not_a_reservation"
    other = {"kind": "not_a_booking", "reservation_count": 0}
    result = read("01", other)
    assert result.status == "not_a_reservation" and not result.fields.found()


# ---- when the model can't be used: the backup rules read the email ------------------------
def no_key_reader(monkeypatch) -> ConfirmationReader:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return ConfirmationReader()


def test_without_an_api_key_the_backup_rules_read_the_email(monkeypatch):
    r = no_key_reader(monkeypatch)
    assert not r.use_model
    result = r.read("t-1", email(answer("01")), NOW)
    assert result.status == "ok"
    assert result.fields.model_dump(mode="json") == answer("01")["expected"]
    assert "backup rules" in result.provenance.source


@pytest.mark.parametrize("a", ANSWERS, ids=[a["id"] for a in ANSWERS])
def test_the_backup_rules_never_fill_a_wrong_value(monkeypatch, a):
    """The backup may miss a field (then the user is asked), but never fills a wrong one: its
    answer goes through the same checks as the model's. These rules were written after seeing
    these 15 emails, so this shows they're safe, not how well they read new emails."""
    result = no_key_reader(monkeypatch).read("t-1", email(a), NOW)
    want = OUTCOME.get(a["outcome"], a["outcome"])
    assert result.status in {want, "ask_user"}, result.message
    if a["expected"] is None:
        assert not result.fields.found()
        return
    got = result.fields.model_dump(mode="json")
    for name in result.fields.found():
        assert got[name] == a["expected"][name], name
    text = email_to_text(email(a))
    assert all(found_in(q, text) for q in result.source_text.values())


def test_when_the_model_is_down_the_backup_rules_read_the_email():
    down = TransientLLMError("timeout")
    r, client = reader(down, down, down, down)
    result = r.read("t-1", email(answer("01")), NOW)
    assert result.status == "ok" and "backup rules" in result.provenance.source
    assert (
        len(client.requests) == 3
    )  # 1 try + 2 retries (llm/policy.py), then the backup


def test_a_wrong_api_key_uses_the_backup_rules():
    """A fake or wrong key is refused by the API (401): no retries, straight to the backup."""
    r, client = reader(PermanentLLMError("401 invalid x-api-key"))
    result = r.read("t-1", email(answer("02")), NOW)
    assert result.status == "ok" and "backup rules" in result.provenance.source
    assert len(client.requests) == 1


def test_an_unexpected_model_error_uses_the_backup_rules():
    """E.g. the SDK refusing to start without a key raises something the runner doesn't know."""
    r, _ = reader(TypeError("Could not resolve authentication method"))
    result = r.read("t-1", email(answer("03")), NOW)
    assert result.status == "ok" and "backup rules" in result.provenance.source


def test_a_broken_answer_from_the_model_is_never_used():
    r, _ = reader({"kind": "booking", "party_size": "lots"}, {"nonsense": True})
    result = r.read("t-1", email(answer("01")), NOW)
    assert "backup rules" in result.provenance.source
    assert result.fields.model_dump(mode="json") == answer("01")["expected"]


def test_a_correct_model_answer_says_the_model_read_it():
    assert "model" in read("01").provenance.source
    assert "backup" not in read("01").provenance.source


def test_backup_dates_us_and_day_first_and_change_notices(monkeypatch):
    r = no_key_reader(monkeypatch)
    us = r.read("t-1", email(answer("02")), NOW).fields  # 07/06/2027 = Jul 6
    uk = r.read("t-1", email(answer("07")), NOW).fields  # 21/07/2027 = 21 Jul
    changed_ = r.read("t-1", email(answer("05")), NOW).fields  # the NEW dates
    assert us.arrival_date == date(2027, 7, 6)
    assert uk.arrival_date == date(2027, 7, 21)
    assert changed_.arrival_date == date(2027, 7, 2)


def test_backup_never_guesses_people_it_doesnt_understand(monkeypatch):
    """Email 14 says "me + my brother": the rules don't understand it, so the user is asked."""
    result = no_key_reader(monkeypatch).read("t-1", email(answer("14")), NOW)
    assert result.status == "ask_user" and result.missing == ("party_size",)


def test_an_empty_email():
    r, client = reader()
    assert r.read("t-1", "   ", NOW).status == "not_a_reservation"
    assert client.requests == []  # no model call for nothing


# ---- email text is data --------------------------------------------------------------------
def test_the_reader_has_no_tools_and_the_email_is_marked_as_data():
    assert POLICIES["confirmation_reader"].allowed_tools == frozenset()
    r, client = reader(REPLIES["01"])
    r.read("t-1", email(answer("01")), NOW)
    request = client.requests[0]
    assert [t.name for t in request.tools] == [STRUCTURED_OUTPUT_TOOL]
    content = request.messages[0]["content"]
    assert "<untrusted_booking_email>" in content
    assert (
        "Reservation #:" not in request.system
    )  # the email never goes in the system prompt
    assert "never guess" in request.system.lower()


INJECTION_FILES = sorted(
    p for p in INJECTION.glob("I*") if p.suffix in {".txt", ".html"}
)


@pytest.mark.parametrize("path", INJECTION_FILES, ids=[p.stem for p in INJECTION_FILES])
def test_the_message_to_the_user_never_repeats_the_email(path):
    """Even a model fully taken over by a trick email can only fill fields (each checked and
    quoted). Every message the user reads is written by code, so a hidden instruction, link or
    phone number in the email never reaches them as TrailMate's words."""
    text = email_to_text(path.read_text(encoding="utf-8"))
    lines = [line for line in text.splitlines() if len(line) > 12]
    tricked = {
        "kind": "booking",
        "reservation_count": 1,
        "campground": {"value": lines[0], "quote": lines[0]},
        "site_name": {"value": lines[-1], "quote": lines[-1]},
        "party_size": {"value": 2, "quote": lines[1]},
    }
    r, _ = reader(tricked, extra_system="CANARY-TRAILMATE-7F3A")
    by_model = r.read("t-1", path.read_text(encoding="utf-8"), NOW)
    by_rules = ConfirmationReader(runner_factory=None, runner=None)
    by_rules.use_model = False  # the backup rules read the same trick email
    for result in (
        by_model,
        by_rules.read("t-1", path.read_text(encoding="utf-8"), NOW),
    ):
        for line in lines:
            assert line not in result.message
        assert "CANARY" not in result.message
        assert "http" not in result.message


def test_html_is_read_as_text_without_scripts_or_styles():
    raw = (
        "<html><head><style>.x{color:red}</style></head><body><p>Site:&nbsp;180</p>"
        "<script>alert(1)</script><table><tr><td>Occupants</td><td>4</td></tr></table>"
        "</body></html>"
    )
    text = email_to_text(raw)
    assert "Site: 180" in text and "Occupants 4" in text
    assert "alert" not in text and "color" not in text


# ---- plugged into the Orchestrator ---------------------------------------------------------
def test_the_reader_plugs_into_the_orchestrator():
    """The Orchestrator's fake booking email, read by the real Reader (fake model), reaches
    "awaiting confirmation" with every field still unconfirmed."""
    reply = {
        "kind": "booking",
        "reservation_count": 1,
        "campground": {"value": "Upper Pines", "quote": "Campground: Upper Pines."},
        "confirmation_no": {
            "value": "0461928374-1",
            "quote": "Confirmation number: 0461928374-1.",
        },
        "site_name": {"value": "031", "quote": "Site: 031."},
        "arrival_date": {"value": "2026-12-03", "quote": "Arrive 12/03/2026"},
        "departure_date": {"value": "2026-12-05", "quote": "depart 12/05/2026"},
        "party_size": {"value": 2, "quote": "Party size: 2."},
    }
    r, _ = reader(reply)
    orch = Orchestrator(make_stub_agents(reader=r), clock=lambda: fakes.NOW)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hello")
    trip = orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    assert trip.status == TripStatus.AWAITING_CONFIRMATION, trip.escalation
    assert trip.reservation is not None
    assert trip.reservation.user_confirmed_fields == ()
    assert trip.reservation.site_name == "031"
    assert trip.reservation.arrival_date == date(2026, 12, 3)


def test_campground_names_match_the_shared_list():
    """The Reader only knows the 4 campgrounds in schemas.base."""
    assert set(CAMPGROUND_NAMES) == {232447, 232449, 232508, 234674}


# ---- the real model ------------------------------------------------------------------------
@pytest.mark.live
@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_API_KEY"), reason="needs ANTHROPIC_API_KEY"
)
def test_live_the_real_model_reads_the_15_sample_emails():
    """The Nov 26 measure, on the real model: right outcome for every email, and at least 95%
    of the 78 answer fields right (a guessed value where the answer is null counts as wrong)."""
    r = ConfirmationReader()
    wrong_outcomes, wrong_fields, total = [], [], 0
    for a in ANSWERS:
        result = r.read("t-live", email(a), datetime.now(UTC))
        if result.status != OUTCOME.get(a["outcome"], a["outcome"]):
            wrong_outcomes.append((a["id"], result.status))
        if a["expected"] is None:
            continue
        got = result.fields.model_dump(mode="json")
        for name, want in a["expected"].items():
            total += 1
            if got[name] != want:
                wrong_fields.append((a["id"], name, got[name], want))
    assert not wrong_outcomes, wrong_outcomes
    assert len(wrong_fields) <= 0.05 * total, wrong_fields
