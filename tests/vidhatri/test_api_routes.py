"""The web API on the stub agents: accounts, CSRF, ownership, every endpoint, and what must
never leave the server."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient
from orch_helpers import REF

from app.api import COOKIE, CSRF_HEADER, INTERNAL_HEADER, Settings, create_app
from app.auth import MAX_FAILURES, Auth, MemoryAuthStore
from orchestrator import Orchestrator, fakes, make_stub_agents
from orchestrator.events import opening_found_event
from orchestrator.scheduler import Scheduler
from orchestrator.stubs import StubMonitor

PASSWORD = "correct horse battery"
KEY = "internal-test-key"


def build(**agents):
    orch = Orchestrator(make_stub_agents(**agents), clock=lambda: fakes.NOW)
    auth = Auth(MemoryAuthStore(), clock=lambda: fakes.NOW)
    app = create_app(
        orch,
        auth,
        Settings(cookie_secure=True, internal_key=KEY),
        clock=lambda: fakes.NOW,
    )
    return orch, auth, app


def hike_day(orch, ref=REF):
    """Move the Orchestrator's clock to the hike's planned start: a hike only starts on its day."""
    hike = next(
        h
        for t in orch.trips.values()
        for d in t.plan.days
        for h in d.hikes
        if f"{d.date.isoformat()}|{h.trail_id}" == ref
    )
    orch.clock = lambda: hike.start_time


class Client:
    """A browser: keeps the cookie and sends the CSRF token the way the web app does."""

    def __init__(self, app, email="a@example.com") -> None:
        self.http = TestClient(app, base_url="https://testserver")
        self.csrf: str | None = None
        self.email = email

    def sign_up(self):
        r = self.http.post(
            "/api/v1/auth/signup",
            json={"email": self.email, "password": PASSWORD, "display_name": "Alex"},
        )
        assert r.status_code == 201, r.text
        self.csrf = r.json()["csrf_token"]
        self.user_id = r.json()["user_id"]
        return self

    def _h(self):
        return {CSRF_HEADER: self.csrf} if self.csrf else {}

    def get(self, path, **kw):
        return self.http.get("/api/v1" + path, **kw)

    def post(self, path, json=None, **kw):
        return self.http.post("/api/v1" + path, json=json, headers=self._h(), **kw)

    def put(self, path, json=None):
        return self.http.put("/api/v1" + path, json=json, headers=self._h())

    def delete(self, path, json=None):
        return self.http.request(
            "DELETE", "/api/v1" + path, json=json, headers=self._h()
        )


@pytest.fixture
def world():
    orch, auth, app = build()
    return orch, auth, app, Client(app).sign_up()


def to_plan_ready(c: Client) -> str:
    trip_id = c.post("/trips").json()["trip_id"]
    assert c.post(f"/trips/{trip_id}/messages", {"message": "hello"}).status_code == 200
    r = c.post(f"/trips/{trip_id}/booking-email", {"email_text": fakes.BOOKING_EMAIL})
    assert r.json()["status"] == "awaiting_confirmation"
    r = c.post(
        f"/trips/{trip_id}/confirm", {"confirmed_fields": list(fakes.ALL_FIELDS)}
    )
    assert r.json()["status"] == "plan_ready", r.text
    return trip_id


# ---- accounts and cookies -----------------------------------------------------------------
def test_signing_up_sets_a_safe_cookie_and_returns_the_csrf_token(world):
    _, _, app, _ = world
    raw = TestClient(app, base_url="https://testserver").post(
        "/api/v1/auth/signup",
        json={"email": "b@example.com", "password": PASSWORD},
    )
    cookie = raw.headers["set-cookie"].lower()
    assert COOKIE in cookie
    assert "httponly" in cookie and "secure" in cookie and "samesite=lax" in cookie
    assert raw.json()["csrf_token"]


def test_a_short_password_and_a_taken_email_are_refused(world):
    _, _, app, _ = world
    http = TestClient(app, base_url="https://testserver")
    r = http.post(
        "/api/v1/auth/signup", json={"email": "c@example.com", "password": "short"}
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_input"
    r = http.post(
        "/api/v1/auth/signup", json={"email": "A@Example.com", "password": PASSWORD}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"


def test_a_wrong_email_and_a_wrong_password_look_the_same(world):
    _, _, app, _ = world
    http = TestClient(app, base_url="https://testserver")
    a = http.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": "x" * 12}
    )
    b = http.post(
        "/api/v1/auth/login", json={"email": "nobody@example.com", "password": "x" * 12}
    )
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_too_many_wrong_passwords_lock_the_account_for_a_while(world):
    _, _, app, _ = world
    http = TestClient(app, base_url="https://testserver")
    for _ in range(MAX_FAILURES):
        http.post(
            "/api/v1/auth/login", json={"email": "a@example.com", "password": "x" * 12}
        )
    locked = http.post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert locked.status_code == 429


def test_no_session_means_401_and_log_out_ends_the_session(world):
    _, _, app, c = world
    assert TestClient(app).get("/api/v1/trips").status_code == 401
    assert c.get("/trips").status_code == 200
    assert c.post("/auth/logout").status_code == 204
    assert c.get("/trips").status_code == 401


def test_the_session_is_stored_only_as_a_hash(world):
    _, auth, _, c = world
    token = c.http.cookies.get(COOKIE)
    assert token and token not in auth.store._sessions  # type: ignore[attr-defined]


# ---- csrf -----------------------------------------------------------------------------------
def test_every_unsafe_request_needs_the_csrf_token(world):
    _, _, _, c = world
    csrf, c.csrf = c.csrf, None
    assert c.post("/trips").status_code == 403
    assert c.put("/me/profile", {}).status_code == 403
    assert c.delete("/me", {"password": PASSWORD}).status_code == 403
    c.csrf = "not-the-token"
    assert c.post("/trips").json()["error"]["code"] == "bad_csrf"
    c.csrf = csrf
    assert c.post("/trips").status_code == 201


# ---- trips: the whole flow ------------------------------------------------------------------
def test_a_user_goes_from_booking_email_to_a_checked_in_hike(world):
    orch, _, _, c = world
    trip_id = to_plan_ready(c)
    view = c.get(f"/trips/{trip_id}").json()
    assert "start_hike" not in view["allowed_actions"]  # the hike is days away
    assert view["plan"] and view["safety"]["status"] == "pass"
    hike_day(orch)
    view = c.get(f"/trips/{trip_id}").json()
    assert view["allowed_actions"][0] == "start_hike"
    r = c.post(f"/trips/{trip_id}/hikes/{REF}/start")
    assert r.json()["status"] == "hike_active"
    assert (
        c.post(f"/trips/{trip_id}/cancel").status_code == 409
    )  # would stop the late alert
    r = c.post(f"/trips/{trip_id}/hikes/{REF}/check-in")
    assert r.json()["status"] == "completed"
    listed = c.get("/trips").json()["trips"]
    assert [t["trip_id"] for t in listed] == [trip_id]


def test_the_chat_reply_comes_back_with_the_trip(world):
    _, _, _, c = world
    trip_id = c.post("/trips").json()["trip_id"]
    r = c.post(
        f"/trips/{trip_id}/messages", {"message": "Upper Pines in December"}
    ).json()
    assert r["intake"]["reply"] and r["intake"]["complete"] is True
    assert r["status"] == "watching"


def test_the_wrong_action_for_the_status_is_a_409_in_plain_words(world):
    _, _, _, c = world
    trip_id = c.post("/trips").json()["trip_id"]
    r = c.post(f"/trips/{trip_id}/confirm", {"confirmed_fields": []})
    assert r.status_code == 409 and r.json()["error"]["code"] == "wrong_status"


def test_a_bad_body_is_a_422_that_names_the_field_and_a_typo_is_refused(world):
    _, _, _, c = world
    trip_id = c.post("/trips").json()["trip_id"]
    r = c.post(f"/trips/{trip_id}/messages", {"message": ""})
    assert r.status_code == 422 and "message" in r.json()["error"]["message"]
    r = c.post(f"/trips/{trip_id}/messages", {"message": "hi", "user_id": "u-other"})
    assert r.status_code == 422  # user_id can never come from the body


def test_the_event_trail_has_no_payloads(world):
    _, _, _, c = world
    trip_id = to_plan_ready(c)
    events = c.get(f"/trips/{trip_id}/events").json()["events"]
    assert [e["type"] for e in events][:2] == ["ReservationConfirmed", "PlanProposed"]
    assert all(set(e) == {"event_id", "type", "producer", "created_at"} for e in events)


# ---- ownership ------------------------------------------------------------------------------
def test_someone_elses_trip_is_a_404_for_every_endpoint(world):
    _, _, app, a = world
    trip_id = to_plan_ready(a)
    b = Client(app, "b@example.com").sign_up()
    paths = [
        ("get", f"/trips/{trip_id}"),
        ("get", f"/trips/{trip_id}/events"),
        ("post", f"/trips/{trip_id}/messages"),
        ("post", f"/trips/{trip_id}/booking-email"),
        ("post", f"/trips/{trip_id}/confirm"),
        ("post", f"/trips/{trip_id}/replan"),
        ("post", f"/trips/{trip_id}/escalation/resolve"),
        ("post", f"/trips/{trip_id}/hikes/{REF}/start"),
        ("post", f"/trips/{trip_id}/hikes/{REF}/check-in"),
        ("post", f"/trips/{trip_id}/hikes/{REF}/extend"),
        ("post", f"/trips/{trip_id}/finish"),
        ("post", f"/trips/{trip_id}/cancel"),
    ]
    bodies = {
        "messages": {"message": "hi"},
        "booking-email": {"email_text": "x"},
        "confirm": {},
        "resolve": {"choice": "cancelled"},
        "extend": {"new_return": "2026-12-04T20:00:00-08:00"},
    }
    for method, path in paths:
        body = next((v for k, v in bodies.items() if path.endswith(k)), None)
        r = b.get(path) if method == "get" else b.post(path, body)
        assert r.status_code == 404, (path, r.status_code)
        assert r.json()["error"]["code"] == "unknown_trip"
    assert b.get("/trips").json()["trips"] == []
    assert a.get(f"/trips/{trip_id}").status_code == 200  # still there for its owner


def test_a_trip_that_does_not_exist_gives_the_same_404(world):
    _, _, _, c = world
    r = c.get("/trips/t-nope")
    assert (
        r.status_code == 404
        and r.json()["error"]["message"] == "We could not find that trip."
    )


# ---- what must never leave the server -------------------------------------------------------
def test_no_phone_number_or_email_appears_in_any_trip_response(world):
    _, _, _, c = world
    seen = []
    trip_id = c.post("/trips").json()["trip_id"]
    seen.append(c.post(f"/trips/{trip_id}/messages", {"message": "hi"}).text)
    seen.append(
        c.post(
            f"/trips/{trip_id}/booking-email", {"email_text": fakes.BOOKING_EMAIL}
        ).text
    )
    seen.append(
        c.post(
            f"/trips/{trip_id}/confirm", {"confirmed_fields": list(fakes.ALL_FIELDS)}
        ).text
    )
    seen.append(c.get(f"/trips/{trip_id}").text)
    seen.append(c.get(f"/trips/{trip_id}/events").text)
    seen.append(c.get("/trips").text)
    blob = "".join(seen)
    assert "+1207555" not in blob and "2075550" not in blob
    assert "emergency_contacts" in blob  # an ID and a name are shown, nothing more


def test_errors_never_show_what_went_wrong_inside():
    orch, _, app = build()
    c = Client(app).sign_up()
    orch.list_trips = lambda user_id: 1 / 0  # type: ignore[method-assign]
    http = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    http.cookies.set(COOKIE, c.http.cookies.get(COOKIE))
    r = http.get("/api/v1/trips")
    assert r.status_code == 500
    assert r.json() == {
        "error": {
            "code": "internal_error",
            "message": "Something went wrong on our side.",
        }
    }


def test_responses_are_not_cached(world):
    _, _, _, c = world
    assert c.get("/trips").headers["cache-control"] == "no-store"


# ---- profile and account --------------------------------------------------------------------
PROFILE = {
    "display_name": "Alex",
    "experience": "monthly",
    "fitness_level": "moderate",
    "recent_longest_miles": 5,
    "recent_climb_ft": 800,
    "contacts": [
        {"role": "self", "name": "Alex", "phone": "+14155550100"},
        {
            "role": "emergency",
            "name": "Sam",
            "relationship": "friend",
            "phone": "+14155550142",
            "informed": True,
        },
    ],
}


def test_the_profile_comes_back_with_masked_numbers_only(world):
    _, _, _, c = world
    r = c.put("/me/profile", PROFILE)
    assert r.status_code == 200, r.text
    assert "4155550142" not in r.text
    sam = next(x for x in r.json()["contacts"] if x["name"] == "Sam")
    assert sam["phone"] == "***-**42"
    assert c.get("/me/profile").json()["profile"]["fitness_level"] == "moderate"


def test_a_contact_sent_by_id_alone_keeps_its_stored_number(world):
    orch, _, _, c = world
    contacts = c.put("/me/profile", PROFILE).json()["contacts"]
    sam = next(x for x in contacts if x["name"] == "Sam")
    again = {
        **PROFILE,
        "contacts": [
            {
                "contact_id": sam["contact_id"],
                "role": "emergency",
                "name": "Samuel",
                "relationship": "friend",
                "informed": True,
            }
        ],
    }
    assert c.put("/me/profile", again).status_code == 200
    stored = orch.users.contacts(c.user_id)
    assert [(x.name, x.phone) for x in stored] == [("Samuel", "+14155550142")]


def test_at_most_two_emergency_contacts_and_a_stranger_contact_id_is_refused(world):
    _, _, _, c = world
    three = {
        **PROFILE,
        "contacts": [
            {
                "role": "emergency",
                "name": n,
                "relationship": "friend",
                "phone": "+14155550101",
            }
            for n in ("A", "B", "C")
        ],
    }
    assert c.put("/me/profile", three).status_code == 422
    stray = {
        **PROFILE,
        "contacts": [
            {
                "contact_id": "someone-elses",
                "role": "emergency",
                "name": "X",
                "phone": "+14155550101",
            }
        ],
    }
    assert c.put("/me/profile", stray).status_code == 422


def test_an_emergency_contact_cannot_be_removed_during_a_hike(world):
    orch, _, _, c = world
    c.put("/me/profile", PROFILE)
    trip_id = to_plan_ready(c)
    hike_day(orch)
    c.post(f"/trips/{trip_id}/hikes/{REF}/start")
    only_me = {**PROFILE, "contacts": PROFILE["contacts"][:1]}
    r = c.put("/me/profile", only_me)
    assert r.status_code == 409


def test_deleting_the_account_needs_the_password_and_waits_for_a_hike(world):
    orch, _, app, c = world
    assert c.delete("/me", {"password": "wrong password!"}).status_code == 403
    trip_id = to_plan_ready(c)
    hike_day(orch)
    c.post(f"/trips/{trip_id}/hikes/{REF}/start")
    assert c.delete("/me", {"password": PASSWORD}).status_code == 409
    c.post(f"/trips/{trip_id}/hikes/{REF}/check-in")
    assert c.delete("/me", {"password": PASSWORD}).status_code == 204
    assert orch.list_trips(c.user_id) == [] and orch.users.profile(c.user_id) is None
    assert c.get("/trips").status_code == 401  # the session went with the account
    again = TestClient(app, base_url="https://testserver").post(
        "/api/v1/auth/login", json={"email": "a@example.com", "password": PASSWORD}
    )
    assert again.status_code == 401


# ---- backend-only endpoints -----------------------------------------------------------------
def test_internal_endpoints_are_off_without_a_key_and_wrong_without_the_right_one(
    world,
):
    orch, auth, _, c = world
    off = create_app(orch, auth, Settings(internal_key=None))
    assert TestClient(off).post("/api/v1/internal/tick/checkins").status_code == 503
    http = TestClient(
        create_app(orch, auth, Settings(internal_key=KEY)),
        base_url="https://testserver",
    )
    assert http.post("/api/v1/internal/tick/checkins").status_code == 401
    bad = http.post("/api/v1/internal/tick/checkins", headers={INTERNAL_HEADER: "nope"})
    assert bad.status_code == 401
    # a signed-in user's cookie does not open them
    http.cookies.set(COOKIE, c.http.cookies.get(COOKIE))
    assert (
        http.post("/api/v1/internal/tick/checkins", headers=c._h()).status_code == 401
    )


def test_the_scheduler_endpoints_turn_an_opening_into_an_alert():
    opening = fakes.make_opening()
    _orch, _auth, app = build(monitor=StubMonitor([opening]))
    c = Client(app).sign_up()
    trip_id = c.post("/trips").json()["trip_id"]
    c.post(f"/trips/{trip_id}/messages", {"message": "hi"})
    http = TestClient(app, base_url="https://testserver")
    r = http.post("/api/v1/internal/tick/availability", headers={INTERNAL_HEADER: KEY})
    assert r.status_code == 200 and r.json()["applied"] == 1
    assert c.get(f"/trips/{trip_id}").json()["status"] == "awaiting_booking"
    again = http.post(
        "/api/v1/internal/tick/availability", headers={INTERNAL_HEADER: KEY}
    )
    assert again.json()["applied"] == 0  # never alerts twice


def test_an_event_from_outside_is_routed_and_a_broken_one_is_refused(world):
    _, _, app, _ = world
    http = TestClient(app, base_url="https://testserver")
    r = http.post(
        "/api/v1/internal/events", json={"nope": 1}, headers={INTERNAL_HEADER: KEY}
    )
    assert r.status_code == 422
    event = json.loads(
        opening_found_event(fakes.make_opening(), "t-x", fakes.NOW).model_dump_json()
    )
    r = http.post("/api/v1/internal/events", json=event, headers={INTERNAL_HEADER: KEY})
    assert r.status_code == 200 and r.json()["applied"] in (0, 1)


# ---- status and the scheduler ---------------------------------------------------------------
def test_health_is_open_and_says_what_is_real():
    from app.wiring import build_runtime

    runtime = build_runtime({"SCHEDULER": "off"})
    app = create_app(
        runtime.orch, runtime.auth, runtime.settings, status=runtime.status
    )
    http = TestClient(app)
    assert http.get("/health").json() == {"ok": True}
    status = http.get("/api/v1/status").json()
    assert status["alerts_reach_people"] is False
    assert "monitor" in status["stub_agents"] and "intake" not in status["stub_agents"]
    assert "planner" not in status["stub_agents"]  # the real Planner is plugged in


def test_a_failing_tick_is_counted_and_never_stops_the_timer():
    orch, _, _ = build()
    scheduler = Scheduler(orch, checkins_every=0.01, availability_every=0.01)
    calls = {"n": 0}

    def boom():
        calls["n"] += 1
        raise RuntimeError("source down")

    orch.poll_availability = boom  # type: ignore[method-assign]

    async def run():
        scheduler.start()
        await asyncio.sleep(0.15)
        await scheduler.stop()

    asyncio.run(run())
    assert calls["n"] >= 2 and scheduler.failures["availability"] == calls["n"]
    assert scheduler.runs["checkins"] >= 2 and scheduler.failures["checkins"] == 0
