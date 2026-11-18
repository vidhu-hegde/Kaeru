"""The Confirmation Reader: booking email -> campground, site and dates, for the user to confirm.

Matches the Orchestrator's port: `read(trip_id, email_text, now) -> ConfirmationResult`.

How it reads (LLM reads, code checks):
1. The email is turned into plain text (HTML too) and given to the LLM inside untrusted tags,
   through the shared runner. The Reader's tool list is empty (llm/policy.py), so a trick in
   the email can't make it do anything.
2. The LLM says what kind of email it is and, for each field, the value and the exact email
   text it read it from.
3. Code checks every field: the quote must really be in the email, the value must be what the
   quote says, the reservation number must look like one, the campground must be one of our 4,
   the site must exist there (campsites.csv), and the group must fit the site. A field that
   fails is left out and the user is asked for it: never guessed.
4. Every message to the user is written by code, so nothing from the email is repeated except
   the quotes shown next to each field.

Backup: when the model can't be used (no API key, a wrong key, the model down or answering
nonsense), plain code rules read the email instead (rules.py). Their answer goes through the
same checks in step 3. The result's provenance says which one read it.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from llm import LLMRunner, untrusted
from schemas.base import CAMPGROUND_NAMES, Provenance
from schemas.confirmation_result import ConfirmationResult, ConfirmedFields
from schemas.reservation import CONFIRMABLE_FIELDS

from . import checks
from .models import Extraction, Read
from .rules import read_by_rules, stay_dates
from .text import email_to_text, found_in, squash

AGENT = "confirmation_reader"  # its policy in llm/policy.py: Sonnet, no tools
PROMPT_FILE = (
    Path(__file__).resolve().parents[2] / "prompts" / "confirmation_reader_v1.md"
)
MAX_QUOTE_CHARS = 300
SOURCE_MODEL = "confirmation reader: model (booking email)"
SOURCE_RULES = "confirmation reader: backup rules (booking email)"
log = logging.getLogger("trailmate.reader")

# Plain words for each field, used when asking the user.
LABELS = {
    "confirmation_no": "reservation number",
    "campground_id": "campground",
    "site_name": "site",
    "arrival_date": "arrival date",
    "departure_date": "departure date",
    "party_size": "number of people",
}
SUPPORTED = (
    "TrailMate supports Upper Pines and North Pines in Yosemite, and Blackwoods and Seawall "
    "in Acadia."
)


class ConfirmationReader:
    """Implements the Orchestrator's `ConfirmationReaderAgent` port."""

    def __init__(
        self,
        runner: LLMRunner | None = None,
        extra_system: str = "",
        runner_factory: Callable[[], LLMRunner] | None = None,
    ) -> None:
        # The real runner is made on first use, and only when there is an API key; without
        # one the backup rules read the email. Tests pass a runner with a fake client.
        self._runner = runner
        self._factory = runner_factory or _default_runner
        self.use_model = (
            runner is not None
            or runner_factory is not None
            or bool(os.environ.get("ANTHROPIC_API_KEY"))
        )
        self.system = PROMPT_FILE.read_text(encoding="utf-8").strip()
        if extra_system:  # e.g. the injection test's canary
            self.system += "\n\n" + extra_system

    @property
    def runner(self) -> LLMRunner:
        if self._runner is None:
            self._runner = self._factory()
        return self._runner

    # ---- the port ----------------------------------------------------------------------
    def read(self, trip_id: str, email_text: str, now: datetime) -> ConfirmationResult:
        text = email_to_text(email_text)
        if not text:
            return _not_a_booking(
                trip_id, _prov(now, SOURCE_RULES), "The email is empty."
            )
        extraction, source = self._extract(text)
        return self._check(trip_id, now, text, extraction, source)

    def _extract(self, text: str) -> tuple[Extraction, str]:
        """The model's reading, or the backup rules' when the model can't be used."""
        if not self.use_model:
            return read_by_rules(text), SOURCE_RULES
        try:
            run = self.runner.run(
                AGENT,
                "Read this booking email.\n\n" + untrusted("booking_email", text),
                system=self.system,
                schema=Extraction,
                fallback=lambda: read_by_rules(text),
            )
        except Exception as err:  # noqa: BLE001 - e.g. the SDK refusing a missing key
            log.warning("model unavailable, using backup rules: %s", type(err).__name__)
            return read_by_rules(text), SOURCE_RULES
        if run.used_fallback or not isinstance(run.parsed, Extraction):
            return run.fallback_value or read_by_rules(text), SOURCE_RULES
        return run.parsed, SOURCE_MODEL

    # ---- code checks -------------------------------------------------------------------
    def _check(
        self, trip_id: str, now: datetime, text: str, ex: Extraction, source: str
    ) -> ConfirmationResult:
        if ex.kind == "cancellation":
            return _not_a_booking(
                trip_id,
                _prov(now, source),
                "This email looks like a cancellation, not a booking, so there's no trip to "
                "plan from it. If you have a new booking, paste that email instead.",
            )
        if ex.kind != "booking":
            return _not_a_booking(
                trip_id,
                _prov(now, source),
                "This doesn't look like a booking confirmation. Please paste the email "
                "Recreation.gov sent when you booked.",
            )

        values: dict[str, Any] = {}
        quotes: dict[str, str] = {}

        def quoted(read: Read) -> tuple[str, str] | None:
            """The value and quote, if the quote is really in the email."""
            if read.value is None or read.quote is None:
                return None
            quote = squash(read.quote)
            if len(quote) > MAX_QUOTE_CHARS or not found_in(quote, text):
                return None
            return str(read.value), quote

        # Campground first: the site is checked against it.
        cg_id: int | None = None
        if got := quoted(ex.campground):
            cg = checks.campground(*got)
            if cg == "other":
                return ConfirmationResult(
                    trip_id=trip_id,
                    provenance=_prov(now, source),
                    status="unsupported_campground",
                    message=f"This booking is for a campground we can't plan yet. {SUPPORTED}",
                )
            if isinstance(cg, int):
                cg_id = cg
                values["campground_id"], quotes["campground_id"] = cg, got[1]

        several = ex.reservation_count > 1 or len(checks.reservation_numbers(text)) > 1
        if not several:
            if (got := quoted(ex.confirmation_no)) and (
                v := checks.confirmation_no(*got)
            ):
                values["confirmation_no"], quotes["confirmation_no"] = v, got[1]
            if (got := quoted(ex.site_name)) and (v := checks.site(*got, cg_id)):
                values["site_name"], quotes["site_name"] = v, got[1]
            got = quoted(ex.party_size)
            n = checks.party_size(*got) if got else None
            if (
                got
                and n is not None
                and checks.fits_site(n, cg_id, values.get("site_name"))
            ):
                values["party_size"], quotes["party_size"] = n, got[1]

        for name in ("arrival_date", "departure_date"):
            read: Read = getattr(ex, name)
            if (got := quoted(read)) and (d := checks.a_date(*got, text)):
                values[name], quotes[name] = d, got[1]
        arrival: date | None = values.get("arrival_date")
        departure: date | None = values.get("departure_date")
        if arrival and departure and departure <= arrival:
            _drop(
                values, quotes, "arrival_date", "departure_date"
            )  # can't both be right

        if several:
            # Keep the campground and dates only if code can see that every reservation in the
            # email shares them (email 09: two sites, same campground and dates). Otherwise a
            # campground from one and dates from another would look like a real booking
            # (Vidhatri and Francesca, #58).
            if checks.campgrounds_named(text) != {values.get("campground_id")}:
                _drop(values, quotes, "campground_id")
            stay = stay_dates(text)
            if not stay or not stay <= {
                values.get("arrival_date"),
                values.get("departure_date"),
            }:
                _drop(values, quotes, "arrival_date", "departure_date")

        # A stay that has already started or ended can't be planned (Francesca, #58).
        arrival = values.get("arrival_date")
        past = arrival is not None and arrival < now.date()
        if past:
            _drop(values, quotes, "arrival_date", "departure_date")

        fields = ConfirmedFields(**values)
        missing = tuple(f for f in CONFIRMABLE_FIELDS if f not in values)
        if not missing:
            return ConfirmationResult(
                trip_id=trip_id,
                provenance=_prov(now, source),
                status="ok",
                fields=fields,
                source_text=quotes,
                message=(
                    f"I read your booking at {CAMPGROUND_NAMES[cg_id]}. Please check each "  # type: ignore[index]
                    "detail against the email text shown next to it, then confirm."
                ),
            )
        ask = ", ".join(LABELS[f] for f in missing)
        if past:
            others = [LABELS[f] for f in missing if not f.endswith("_date")]
            also = f", and the {', '.join(others)}" if others else ""
            message = (
                "The dates in this email are in the past. Please enter your trip dates"
                f"{also}."
            )
        elif several:
            message = (
                "This email has more than one reservation. Which one is yours? Please enter "
                f"the {ask}."
            )
        elif values:
            message = f"I read part of your booking. Please check what I found, and enter the {ask}."
        else:
            message = f"I couldn't find the booking details. Please enter the {ask}."
        return _ask(trip_id, _prov(now, source), fields, quotes, message)


# ---- helpers -------------------------------------------------------------------------------
def _default_runner() -> LLMRunner:
    from llm import AnthropicClient

    return LLMRunner(AnthropicClient())


def _drop(values: dict[str, Any], quotes: dict[str, str], *names: str) -> None:
    """Leave these fields out (the user is asked for them)."""
    for name in names:
        values.pop(name, None)
        quotes.pop(name, None)


def _prov(now: datetime, source: str) -> Provenance:
    return Provenance(source=source, fetched_at=now)


def _not_a_booking(trip_id: str, prov: Provenance, message: str) -> ConfirmationResult:
    return ConfirmationResult(
        trip_id=trip_id,
        provenance=prov,
        status="not_a_reservation",
        message=message,
    )


def _ask(
    trip_id: str,
    prov: Provenance,
    fields: ConfirmedFields,
    quotes: dict[str, str],
    message: str,
) -> ConfirmationResult:
    return ConfirmationResult(
        trip_id=trip_id,
        provenance=prov,
        status="ask_user",
        fields=fields,
        source_text=quotes,
        missing=tuple(f for f in CONFIRMABLE_FIELDS if f not in fields.found()),
        message=message,
    )
