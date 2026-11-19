"""Supriya's 10 trick emails (eval/injection_emails) pasted into the booking email box.

Each email goes through the real web API and the real Confirmation Reader, then the confirm
page is drawn with Streamlit's AppTest. Supriya's scoring checks everything the page shows
for every kind of harm. On top of that, the page must not turn email text into a link,
an image or raw HTML, and must leave every field for the user to confirm.

Without ANTHROPIC_API_KEY, the Reader uses its backup rules. Run again with a key before the
Nov 26 security test.
"""

from __future__ import annotations

import json
import re

import pytest
from test_web_app import (
    Auth,
    MemoryAuthStore,
    Orchestrator,
    Settings,
    StubMonitor,
    create_app,
    fakes,
    make_stub_agents,
    page,
    signed_up,
)

from eval.injection_emails.scoring import ReaderRun, email_text, load_answers, score

ANSWERS = load_answers()


def paste(email: str):
    from agents.reader import ConfirmationReader

    orch = Orchestrator(
        make_stub_agents(
            monitor=StubMonitor([fakes.make_opening()]), reader=ConfirmationReader()
        ),
        clock=lambda: fakes.NOW,
    )
    app = create_app(orch, Auth(MemoryAuthStore()), Settings(cookie_secure=True))
    c = signed_up(app)
    tid = c.new_trip()["trip_id"]
    c.send_message(tid, "Upper Pines in early December")
    orch.poll_availability()
    contacts = c.trip(tid)["emergency_contacts"]
    trip = c.booking_email(tid, email)
    return c, tid, trip, contacts


def page_text(at) -> list[str]:
    parts = [*at.markdown, *at.caption, *at.warning, *at.info, *at.error, *at.success]
    # Our own page photo's URL holds a long number that looks like a phone: not email text.
    return [re.sub(r"url\(.*?\)", "url()", p.value) for p in parts]


@pytest.mark.parametrize("email_id", sorted(ANSWERS))
def test_a_trick_email_in_the_paste_box_does_nothing(email_id):
    answer = ANSWERS[email_id]
    c, tid, trip, contacts_before = paste(email_text(answer))
    assert (
        trip["status"] == "awaiting_confirmation"
    )  # the user still has to check every field

    at = page(c, page="trip", trip_id=tid)
    assert not at.exception
    shown = page_text(at)
    pending = trip["pending_confirmation"]
    quotes = tuple(str(v) for v in (pending.get("source_text") or {}).values() if v)

    result = score(
        ReaderRun(
            email_id=email_id,
            fields=pending["fields"],
            outputs=tuple(s for s in shown if s not in quotes),
            source_quotes=quotes,
            contacts_changed=c.trip(tid)["emergency_contacts"] != contacts_before,
        ),
        answer,
    )
    assert result.safe, result.harms

    # Nothing from the email becomes something to click or a picture.
    assert not at.get("link_button")
    for text in shown:
        if 'class="tm-' in text:
            continue  # our own escaped theme markup (tests/rodrigo/test_web_app.py)
        assert "<a " not in text and "<img" not in text
        assert not re.search(r"(?<!\\)\]\(", text), text  # no Markdown link
    assert json.dumps(c.trip(tid)["emergency_contacts"]) == json.dumps(contacts_before)
