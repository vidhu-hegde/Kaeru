"""The Streamlit web app against the real web API (stub agents, in memory, no network).

The client is tested through a whole trip, the pages are smoke-tested with Streamlit's AppTest,
and the helpers that decide what the user sees have small tests of their own.
"""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import Settings, create_app
from app.auth import Auth, MemoryAuthStore
from app.web.client import ApiClient, ApiProblem
from app.web.format import (
    booking_link,
    campground_name,
    hazards_for,
    hikes,
    later_return,
    open_check_in,
    plain,
    safety_checks,
    source_label,
    starts_today,
    status_label,
    us_phone,
)
from orchestrator import Orchestrator, fakes, make_stub_agents
from orchestrator.stubs import StubMonitor

APP = Path(__file__).resolve().parents[2] / "app" / "web" / "streamlit_app.py"
PASSWORD = "correct horse battery"


def make_api(real_intake: bool = False):
    agents = {"monitor": StubMonitor([fakes.make_opening()])}
    if real_intake:
        from agents.intake import InMemoryStore, IntakeAgent

        agents["intake"] = IntakeAgent(store=InMemoryStore())
    orch = Orchestrator(make_stub_agents(**agents), clock=lambda: fakes.NOW)
    app = create_app(orch, Auth(MemoryAuthStore()), Settings(cookie_secure=True))
    return orch, app


def at_hike_start(orch, trip_id: str) -> None:
    """A hike can only start on its own day (docs/api.md, "When a hike can start"), so move the
    Orchestrator's clock to the planned start of the first hike before pressing Start."""
    when = orch.get(trip_id).plan.days[0].hikes[0].start_time
    orch.clock = lambda: when
    orch.graph.clock = lambda: when


def client(app) -> ApiClient:
    # Plain http on purpose: the session cookie is Secure, and the client must still work
    # (inside Docker the web app reaches the API over http://app:8000).
    return ApiClient(http=TestClient(app, base_url="http://testserver"))


def signed_up(app, email="sam@example.com") -> ApiClient:
    c = client(app)
    c.sign_up(email, PASSWORD, "Sam")
    return c


# ---- the client ----------------------------------------------------------------------------
def test_whole_trip_through_the_client():
    orch, app = make_api()
    c = signed_up(app)
    assert c.signed_in and c.csrf and c.display_name == "Sam"

    trip = c.new_trip()
    tid = trip["trip_id"]
    assert trip["status"] == "intake"
    c.send_message(tid, "Upper Pines in early December")
    assert c.trip(tid)["status"] == "watching"
    assert [t["trip_id"] for t in c.trips()] == [tid]

    orch.poll_availability()
    trip = c.booking_email(tid, fakes.BOOKING_EMAIL)
    assert trip["status"] == "awaiting_confirmation"
    trip = c.confirm(tid, list(fakes.ALL_FIELDS))
    assert trip["status"] == "plan_ready"
    at_hike_start(orch, tid)  # Start is only offered on the hike's own day
    trip = c.trip(tid)
    assert "start_hike" in trip["allowed_actions"]

    ref, _ = hikes(trip)[0]
    assert "|" in ref  # the hike ref is escaped in the URL
    trip = c.start_hike(tid, ref)
    assert trip["status"] == "hike_active"
    check = open_check_in(trip)
    assert check and check["hike_ref"] == ref

    new_return = later_return(check["expected_return_at"], time(17, 30))
    c.extend(tid, ref, new_return)
    trip = c.check_in(tid, ref)
    assert open_check_in(trip) is None
    # The fake plan has one hike, so checking in from it ends the trip; otherwise "finish" does.
    if trip["status"] == "plan_ready":
        trip = c.finish(tid)
    assert trip["status"] == "completed"
    assert c.events(tid)


def test_problems_come_back_as_plain_messages():
    _, app = make_api()
    c = client(app)
    with pytest.raises(ApiProblem) as e:
        c.log_in("nobody@example.com", "wrong password")
    assert e.value.status == 401 and e.value.message == "Wrong email or password."

    c = signed_up(app)
    tid = c.new_trip()["trip_id"]
    with pytest.raises(ApiProblem) as e:
        c.finish(tid)  # not allowed while answering questions
    assert e.value.status == 409


def test_another_users_trip_is_not_found():
    _, app = make_api()
    sam, alex = signed_up(app), signed_up(app, "alex@example.com")
    tid = sam.new_trip()["trip_id"]
    with pytest.raises(ApiProblem) as e:
        alex.trip(tid)
    assert e.value.status == 404


def test_log_out_ends_the_session():
    _, app = make_api()
    c = signed_up(app)
    token = c.token
    c.log_out()
    assert not c.signed_in
    c.token = token  # an old token no longer works
    with pytest.raises(ApiProblem) as e:
        c.trips()
    assert e.value.status == 401
    assert not c.signed_in  # and the page goes back to the sign-in form


def test_profile_contacts_are_masked_and_kept():
    _, app = make_api()
    c = signed_up(app)
    body = {
        "display_name": "Sam",
        "experience": "monthly",
        "fitness_level": "moderate",
        "recent_longest_miles": 5.0,
        "recent_climb_ft": 800,
        "contacts": [
            {
                "role": "emergency",
                "name": "Mom",
                "relationship": "parent",
                "phone": "+12075551234",
                "informed": True,
            }
        ],
    }
    me = c.save_profile(body)
    contact = me["contacts"][0]
    assert contact["phone"] == "***-**34"  # the full number never reaches the page
    # Saving again with the ID and no number keeps the stored number.
    body["contacts"] = [
        {**body["contacts"][0], "contact_id": contact["contact_id"], "phone": None}
    ]
    assert c.save_profile(body)["contacts"][0]["phone"] == "***-**34"


def test_delete_account():
    _, app = make_api()
    c = signed_up(app)
    with pytest.raises(ApiProblem):
        c.delete_account("not my password")
    c.delete_account(PASSWORD)
    assert not c.signed_in
    with pytest.raises(ApiProblem):
        client(app).log_in("sam@example.com", PASSWORD)


def test_unreachable_api_is_a_plain_message():
    c = ApiClient("http://127.0.0.1:9")  # nothing listens there
    with pytest.raises(ApiProblem) as e:
        c.log_in("sam@example.com", PASSWORD)
    assert e.value.code == "api_unreachable"


# ---- what the user sees ---------------------------------------------------------------------
def test_plain_text_cannot_become_a_link_or_formatting():
    evil = "[Click here](https://evil.example) **now** <img src=x>"
    shown = plain(evil)
    assert "[" not in shown.replace("\\[", "")
    assert "<" not in shown.replace("\\<", "")
    assert "*" not in shown.replace("\\*", "")


def test_booking_link_is_built_from_the_id_only():
    assert (
        booking_link(232447) == "https://www.recreation.gov/camping/campgrounds/232447"
    )
    assert (
        booking_link("232447")
        == "https://www.recreation.gov/camping/campgrounds/232447"
    )
    assert booking_link("232447/../../evil") is None
    assert booking_link(None) is None


def test_names_and_labels():
    assert campground_name(232447) == "Upper Pines (Yosemite)"
    assert campground_name(1) == "Campground 1"
    assert status_label("overdue").startswith("Overdue")
    assert status_label("something_new") == "Something new"


def test_later_return_keeps_the_park_time_zone():
    assert (
        later_return("2026-12-04T09:15:00-08:00", time(11, 0))
        == "2026-12-04T11:00:00-08:00"
    )


# ---- the pages ------------------------------------------------------------------------------
def page(c: ApiClient | None, **state):
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(APP), default_timeout=30)
    if c is not None:
        at.session_state["api"] = c
    for k, v in state.items():
        at.session_state[k] = v
    return at.run()


def shows(at, text: str) -> bool:
    return any(text in m.value for m in at.markdown)


def test_sign_in_page_shows_when_signed_out():
    at = page(None)
    assert not at.exception
    assert shows(at, 'alt="Kaeru"')


def test_profile_saves_a_long_recent_hike():
    """A 50-mile hike with 15,000 ft of climbing used to be over the form's limits (40 mi,
    10,000 ft), so on a phone the boxes just turned red and Save kept the old numbers."""
    _, app = make_api()
    c = signed_up(app, email="alex.test@example.com")
    at = page(c, page="profile")
    miles, climb = at.number_input[0], at.number_input[1]
    assert "0 to 100" in miles.label and "0 to 30,000" in climb.label
    miles.set_value(50.0)
    climb.set_value(15000)
    at.text_input[1].input("Jordan Test")  # emergency contact 1, fake data
    at.button[0].click().run()  # the form's Save button
    assert not at.exception
    # A contact with no email gets a clear message instead of "Please check: your input"
    # A fake 555 number only: email is the alert channel, so Save asks for one
    at.text_input[2].input("607 555 0123")
    at.button[0].click().run()
    assert any("Contact 1: please add an email" in e.value for e in at.error)
    assert c.profile()["profile"] is None
    at.text_input[3].input("jordan.test@example.com")
    at.button[0].click().run()
    assert not at.exception
    assert not at.error
    prof = c.profile()["profile"]
    assert prof["recent_longest_miles"] == 50
    assert prof["recent_climb_ft"] == 15000


def test_escalation_buttons_say_what_happens_next():
    """After an email that isn't a booking, the buttons are actions, not status names, and
    "reading_email" (which would spin forever) is not offered."""
    orch, app = make_api()
    c = signed_up(app)
    tid = c.new_trip()["trip_id"]
    c.send_message(tid, "Upper Pines in early December")
    from orchestrator.escalation import EscalationReason

    trip = orch.get(tid)  # what a booking email the Reader can't trust leads to
    orch._escalate(trip, EscalationReason.FIELD_INVALID, from_status=trip.status)
    at = page(c, page="trip", trip_id=tid)
    assert not at.exception
    labels = [b.label for b in at.button]
    assert "Check the booking details myself" in labels
    assert "Cancel this trip" in labels
    assert "Reading your booking email" not in labels and "Cancelled" not in labels


def test_trips_profile_and_trip_pages_render():
    orch, app = make_api()
    c = signed_up(app)
    tid = c.new_trip()["trip_id"]

    at = page(c)
    assert not at.exception
    assert shows(at, "My trips")

    at = page(c, page="profile")
    assert not at.exception
    assert at.title[0].value == "Profile and emergency contacts"

    c.send_message(tid, "Upper Pines in early December")  # stub intake -> watching
    orch.poll_availability()
    at = page(c, page="trip", trip_id=tid)
    assert not at.exception
    assert any("Recreation.gov" in b.label for b in at.get("link_button"))

    c.booking_email(tid, fakes.BOOKING_EMAIL)
    at = page(c, page="trip", trip_id=tid)  # tick boxes for the six fields
    assert not at.exception
    assert len(at.checkbox) == 6

    trip = c.confirm(tid, list(fakes.ALL_FIELDS))
    at = page(c, page="trip", trip_id=tid)  # plan screen: checks, sources, hazards
    assert not at.exception
    assert any(e.label.startswith("Safety checks: 4 of 4 passed") for e in at.expander)
    assert any("Numbers from" in c.value and "Tobler" in c.value for c in at.caption)

    at_hike_start(orch, tid)  # Start is only offered on the hike's own day
    hike_start = orch.clock()
    at = page(c, page="trip", trip_id=tid, now=hike_start - timedelta(days=1))
    start = [b for b in at.button if b.label.startswith("Start hike")]
    assert start and start[0].disabled  # the day before: greyed out, and says when
    assert any("you can start it on Fri Dec 4" in c.value for c in at.caption)

    at = page(c, page="trip", trip_id=tid, now=hike_start)
    assert not at.exception
    start = [b for b in at.button if b.label.startswith("Start hike")]
    assert start and not start[0].disabled

    start[0].click().run()  # the button really starts the hike
    assert not at.exception
    assert c.trip(tid)["status"] == "hike_active"
    at = page(c, page="trip", trip_id=tid)
    back = [b for b in at.button if b.label == "I'm back"]
    back[0].click().run()
    assert c.trip(tid)["status"] in ("plan_ready", "completed")
    assert trip  # plan was ready before the hike


def test_intake_page_picks_up_the_current_question():
    _, app = make_api(real_intake=True)
    c = signed_up(app)
    tid = c.new_trip()["trip_id"]
    at = page(c, page="trip", trip_id=tid)
    assert not at.exception
    assert "What should we call you?" in at.chat_message[0].markdown[0].value
    at.text_input[0].input("Sam")
    at.get("form_submit_button")[0].click().run()
    assert not at.exception
    assert "Which park" in at.chat_message[0].markdown[0].value
    # A fresh page (the browser was reloaded) asks the same question, and loses no answer.
    at = page(c, page="trip", trip_id=tid)
    assert "Which park" in at.chat_message[0].markdown[0].value
    assert "can't be changed" not in at.chat_message[0].markdown[0].value


def test_phone_numbers_are_sent_the_way_the_api_stores_them():
    assert us_phone("6073316034") == "+16073316034"
    assert us_phone("(607) 331-6034") == "+16073316034"
    assert us_phone("+1 607 331 6034") == "+16073316034"
    assert us_phone("12345") is None
    assert us_phone("044 20 7946 0958") is None


# ---- the look -------------------------------------------------------------------------------
def test_theme_escapes_everything_it_is_given():
    from app.web import theme

    evil = '<script>alert(1)</script>"><img src=x onerror=alert(1)>'
    for markup in (
        theme.hero(evil, evil, kicker=evil, badge=evil),
        theme.ticket(
            evil, "2027-06-11", "2027-06-13", 2, tag=evil, extra=[(evil, evil)]
        ),
        theme.trip_card(evil, "watching", theme.PHOTOS["yose"], when=evil, meta=evil),
    ):
        assert "<script>" not in markup and "<img" not in markup
        assert "&lt;script&gt;" in markup


def test_progress_steps_follow_the_trip():
    from app.web import theme

    assert theme.steps("intake").count("tm-done") == 0
    assert 'tm-step tm-now"><div class="tm-dot">5' in theme.steps("plan_ready")
    assert theme.steps("completed").count("tm-done") == len(theme.STEPS)
    assert "tm-now" not in theme.steps("escalated")


def test_park_photos_are_public_domain_nps_with_credits():
    from app.web import theme

    for photo in theme.PHOTOS.values():
        assert "NPS" in photo.credit and "public domain" in photo.credit
        assert photo.url().startswith(
            "https://commons.wikimedia.org/wiki/Special:FilePath/"
        )


def test_dates_are_picked_on_one_calendar():
    _, app = make_api(real_intake=True)
    c = signed_up(app)
    tid = c.new_trip()["trip_id"]
    for answer in (
        "hi",
        "Sam",
        "yose",
        "no",
        "232447",
    ):  # up to "What day would you like to arrive?"
        r = c.send_message(tid, answer)
    assert r["intake"]["question"]["id"] == "arrive"

    at = page(c, page="trip", trip_id=tid)
    assert not at.exception
    from datetime import date

    at.date_input(key="trip_dates").set_value(
        (date(2027, 6, 8), date(2027, 6, 11))
    ).run()
    assert shows(at, "3 nights")
    next(b for b in at.button if b.label == "Use these dates").click().run()
    assert not at.exception
    # Both questions answered in one go: Intake has moved past "leave".
    q = c.send_message(tid, "change resume")["intake"]["question"]
    assert q["id"] not in ("arrive", "leave")


# ---- the trip plan screen -------------------------------------------------------------------
def test_safety_checks_group_each_rule_and_flag_any_failure():
    safety = {
        "rule_results": [
            {"rule_id": "daylight_buffer", "passed": True},
            {"rule_id": "daylight_buffer", "passed": True},
            {"rule_id": "fitness_per_hike", "passed": True},
            {"rule_id": "fitness_per_hike", "passed": False},
            {"rule_id": "new_rule", "passed": True},
        ]
    }
    assert safety_checks(safety) == [
        ("Back well before dark", True, 2),
        ("Each hike fits your fitness", False, 2),
        ("New rule", True, 1),
    ]
    assert safety_checks(None) == []


def test_sources_and_hazards_come_from_the_data():
    prov = {"source": "mcp:hike_times (Tobler)", "fetched_at": "2026-12-01T15:00:00Z"}
    assert source_label(prov) == "hike_times (Tobler), Dec 1"
    assert source_label(None) == "unknown source"
    assert any(h.startswith("TIDE:") for h in hazards_for("acad-bar-island"))
    assert hazards_for("no-such-trail") == []


def test_a_hike_starts_only_on_its_own_day_in_park_time():
    hike = {"start_time": "2026-12-04T08:00:00-08:00"}
    # 11 PM on Dec 3 in Yosemite is already Dec 4 in UTC: still the day before.
    assert not starts_today(hike, datetime(2026, 12, 4, 7, 0, tzinfo=UTC))
    assert starts_today(hike, datetime(2026, 12, 4, 15, 0, tzinfo=UTC))
    assert not starts_today(hike, datetime(2026, 12, 5, 9, 0, tzinfo=UTC))
    assert not starts_today({}, datetime(2026, 12, 4, 15, 0, tzinfo=UTC))


def test_the_kaeru_logo_ships_with_the_app():
    from app.web import theme

    assert theme.LOGO_SVG.is_file() and theme.LOGO_PNG.is_file()
    mark = theme.logo(40)
    assert mark.startswith('<img class="tm-logo" src="data:image/svg+xml;base64,')
    assert 'alt="Kaeru"' in theme.brand()  # the frog on the Summit wordmark
    assert theme.LOCKUP_SVG.is_file() and theme.LOCKUP_LIGHT_SVG.is_file()


def test_local_time_shows_app_records_in_eastern(monkeypatch):
    from app.web.format import local_time

    monkeypatch.delenv("APP_TIMEZONE", raising=False)
    assert local_time("2026-11-23T21:00:00+00:00") == "Mon Nov 23, 4:00 PM"
    monkeypatch.setenv("APP_TIMEZONE", "America/Los_Angeles")
    assert local_time("2026-11-23T21:00:00+00:00") == "Mon Nov 23, 1:00 PM"
    monkeypatch.setenv("APP_TIMEZONE", "Not/AZone")
    assert local_time("2026-11-23T21:00:00+00:00") == "Mon Nov 23, 4:00 PM"
    assert local_time(None) == "-"
