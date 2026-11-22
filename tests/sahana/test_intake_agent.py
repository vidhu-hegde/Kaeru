"""Tests for the Intake agent (agents/intake/).

The task: profile, fitness level, up to 2 emergency contacts and a campsite watch, one question
at a time. Changing one answer never loses the others.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from agents.intake import InMemoryStore, IntakeAgent

NOW = datetime(2026, 11, 12, 15, 0, tzinfo=UTC)

# A full watch conversation: (question id, answer).
WATCH_TRIP = [
    ("name", "Maya"),
    ("park", "Yosemite National Park"),
    ("has_booking", "no"),
    ("campgrounds", "Upper Pines"),
    ("arrive", "2027-06-10"),
    ("leave", "2027-06-13"),
    ("min_nights", "2"),
    ("people", "4"),
    ("sleeping", "An RV or motorhome"),
    ("vehicle_length", "25–30 ft"),
    ("self_phone", "207 555 0123"),
    ("self_email", "maya@example.com"),
    ("experience", "A few times a year"),
    ("fitness", "good"),
    ("recent_miles", "8–12 miles"),
    ("recent_climb", "long"),
    ("ec1_name", "Sam"),
    ("ec1_relationship", "Friend"),
    ("ec1_phone", "(415) 555-0199"),
    ("ec1_email", "sam@example.com"),
    ("ec1_informed", "yes"),
    ("add_second", "no"),
]

BOOKED_TRIP = [
    ("name", "Lee"),
    ("park", "acad"),
    ("has_booking", "Yes, I have a booking."),
    ("self_phone", "207 555 0188"),  # asked of everyone: check-in reminders
    ("self_email", "lee@example.com"),  # asked of everyone too (#84)
    ("experience", "rarely"),
    ("fitness", "beginner"),
    ("recent_miles", "none"),
    ("ec1_name", "Ana"),
    ("ec1_relationship", "parent"),
    ("ec1_phone", "617-555-0142"),
    ("ec1_email", "ana@example.com"),
    ("ec1_informed", "not_yet"),
    ("add_second", "no"),
]


def make() -> IntakeAgent:
    return IntakeAgent(clock=lambda: NOW)


def run(agent: IntakeAgent, answers, trip="t-1", save=True):
    """Answer each question in order, checking it's the one being asked."""
    r = agent.handle(trip, "hello")
    for qid, value in answers:
        assert r.question is not None and r.question.id == qid, (qid, r.reply)
        r = agent.handle(trip, value)
    if save:
        assert r.question.id == "review", r.reply
        r = agent.handle(trip, "save")
    return r


def current(r) -> str | None:
    return r.question.id if r.question else None


# ---- the happy paths --------------------------------------------------------------------
def test_a_watch_trip_produces_profile_contacts_and_watch():
    r = run(make(), WATCH_TRIP)
    assert r.complete and not r.has_booking and r.question is None

    w = r.watch
    assert w.trip_id == "t-1" and w.campground_ids == (232447,)
    assert (w.start_date, w.end_date, w.min_nights) == (
        date(2027, 6, 10),
        date(2027, 6, 13),
        2,
    )
    assert w.filters.min_people == 4
    assert w.filters.site_types == ("STANDARD NONELECTRIC", "RV NONELECTRIC")
    assert w.filters.equipment == ("RV",) and w.filters.vehicle_length_ft == 30
    assert w.filters.accessible is None
    assert w.quiet_hours.timezone == "America/Los_Angeles"
    assert w.nickname == "Upper Pines, Jun 10–13"
    assert w.contact_ref == "u-t-1-self"

    p = r.profile
    assert (p.display_name, p.experience, p.fitness_level) == (
        "Maya",
        "few_per_year",
        "good",
    )
    # Middle of each range, not the top (8-12 miles -> 10, a long climb 1,000-2,000 -> 1,500).
    assert (p.recent_longest_miles, p.recent_climb_ft) == (10.0, 1500)
    assert isinstance(p.recent_climb_ft, int)  # whole feet, like the shared format

    roles = {c.role: c for c in r.contacts}
    assert (
        roles["self"].phone == "+12075550123"
        and roles["self"].email == "maya@example.com"
    )
    assert (
        roles["emergency"].phone == "+14155550199"
        and roles["emergency"].informed is True
    )
    assert w.contact_ref == roles["self"].contact_id


def test_the_saved_watch_message_is_honest_about_replay():
    """ADR 006 (#38): the demo replays saved data and never polls the live site, so Intake
    must not promise live watching or alerts 'the moment' a site opens."""
    r = run(make(), WATCH_TRIP)
    assert (
        "saved campsite data" in r.reply
        and "not the live Recreation.gov site" in r.reply
    )
    assert "the moment" not in r.reply

    from agents.intake.questions import BY_ID

    assert "the moment" not in str(BY_ID["self_phone"].text)  # Q10


def test_a_booked_trip_skips_the_watch_questions():
    r = run(make(), BOOKED_TRIP)
    assert r.complete and r.has_booking and r.watch is None
    roles = {c.role: c for c in r.contacts}
    # Their own number is asked too: the Check-in Monitor texts the hiker when they're due back.
    assert roles["self"].phone == "+12075550188"
    # Email is the live channel (#84): the booked hiker gets check-in reminders there, and
    # the emergency contact gets the late-hiker alert there.
    assert roles["self"].email == "lee@example.com"
    assert roles["emergency"].email == "ana@example.com"
    assert roles["emergency"].informed is False
    assert r.profile.recent_longest_miles is None and r.profile.recent_climb_ft is None
    assert "booking email" in r.reply


def test_q10_wording_fits_watch_and_booked_users():
    agent = make()
    r = agent.handle("t-1", "hello")
    for _, value in WATCH_TRIP[:10]:  # up to self_phone on the watch path
        r = agent.handle("t-1", value)
    assert r.question.id == "self_phone" and "campsite opening" in r.question.text

    booked = make()
    r = booked.handle("t-2", "hello")
    for _, value in BOOKED_TRIP[:3]:
        r = booked.handle("t-2", value)
    assert r.question.id == "self_phone"
    assert "check in" in r.question.text and "campsite" not in r.question.text


def test_a_contact_cannot_use_the_users_own_number_with_a_booking_too():
    agent = make()
    r = agent.handle("t-1", "hello")
    for qid, value in BOOKED_TRIP:
        if qid == "ec1_phone":
            break
        r = agent.handle("t-1", value)
    r = agent.handle("t-1", "207 555 0188")  # the user's own number from BOOKED_TRIP
    assert r.question.id == "ec1_phone" and "your own number" in r.reply


# ---- email: the channel that reaches people (#84) --------------------------------------------
def answer_until(agent: IntakeAgent, trip: list, stop: str):
    """Answer `trip` in order up to (not including) question `stop`."""
    r = agent.handle("t-1", "hello")
    for qid, value in trip:
        if qid == stop:
            return r
        r = agent.handle("t-1", value)
    raise AssertionError(stop)


def test_every_user_is_asked_for_an_email_and_told_why():
    watch = answer_until(make(), WATCH_TRIP, "self_email")
    assert watch.question.id == "self_email"
    assert "campsite opening" in watch.question.text
    assert "check in" in watch.question.text
    booked = answer_until(make(), BOOKED_TRIP, "self_email")
    assert booked.question.id == "self_email"  # asked with a booking too (#84)
    assert "check in" in booked.question.text
    assert "campsite" not in booked.question.text
    for r in (watch, booked):  # email is the main channel now, not a backup for texts
        assert "text doesn't come through" not in r.question.text


def test_nothing_promises_a_text_while_email_is_the_only_channel():
    """Francesca on #97: email is the only live channel, so no question or message may say
    "we'll text you". The phone is still asked, for a paid SMS account later."""
    from agents.intake.agent import DONE_WATCH
    from agents.intake.questions import QUESTIONS

    for trip in (WATCH_TRIP, BOOKED_TRIP):
        r = answer_until(make(), trip, "self_phone")
        assert r.question.id == "self_phone"
        assert "email for now" in r.question.text
        assert "We'll text you" not in r.question.text
    assert "we'll email you" in DONE_WATCH and "text" not in DONE_WATCH
    night = next(q for q in QUESTIONS if q.id == "night_alerts")
    # Quiet hours only hold back texts: the campsite email always goes out at once.
    assert "Emails about campsite openings arrive right away" in night.text
    assert {c.label for c in night.choices({})} == {
        "Yes, text me anytime. Openings go fast.",
        "No texts between 10 pm and 7 am, just the email.",
    }


def test_the_review_screen_says_emails_still_arrive_at_night():
    agent = make()
    r = agent.handle("t-1", "hello")
    for _, value in WATCH_TRIP:
        r = agent.handle("t-1", value)
    assert r.question.id == "review"
    assert (
        "- Night alerts: No campsite texts 10 pm to 7 am (emails still arrive)"
        in r.reply
    )


def test_every_emergency_contact_is_asked_for_an_email():
    r = answer_until(make(), BOOKED_TRIP, "ec1_email")
    assert r.question.id == "ec1_email"
    assert "late back from a hike" in r.question.text


def test_a_contact_cannot_use_the_users_own_email():
    agent = make()
    answer_until(agent, BOOKED_TRIP, "ec1_email")
    r = agent.handle(
        "t-1", "Lee@Example.com"
    )  # BOOKED_TRIP's own email, other capitals
    assert r.question.id == "ec1_email" and "your own email" in r.reply
    r = agent.handle("t-1", "ana.example.com")
    assert r.question.id == "ec1_email" and "email" in r.reply.lower()
    r = agent.handle("t-1", "ana@example.com")
    assert r.question.id == "ec1_informed"


def test_the_second_contact_cannot_repeat_the_first_email():
    trip = [*BOOKED_TRIP[:-1], ("add_second", "yes")]
    agent = make()
    r = agent.handle("t-1", "hello")
    for _, value in trip:
        r = agent.handle("t-1", value)
    for value in ("Jo", "friend", "312 555 0177"):
        r = agent.handle("t-1", value)
    assert r.question.id == "ec2_email"
    r = agent.handle("t-1", "ANA@example.com")
    assert r.question.id == "ec2_email" and "first contact" in r.reply


def test_the_review_screen_shows_the_contact_email():
    agent = make()
    r = agent.handle("t-1", "hello")
    for _, value in BOOKED_TRIP:
        r = agent.handle("t-1", value)
    assert r.question.id == "review"
    assert "- Their email: ana@example.com" in r.reply
    assert "- Your email: lee@example.com" in r.reply


def test_contacts_saved_before_emails_are_kept_without_one():
    """Answers saved before #84 have no emails. The contacts are kept (never silently
    dropped) with no email, so the Orchestrator's "no email" warning at Start can catch it."""
    from agents.intake.session import IntakeSession, SessionState

    old = {
        "name": "Lee",
        "park": "acad",
        "has_booking": "yes",
        "self_phone": "+12075550188",
        "ec1_name": "Ana",
        "ec1_relationship": "parent",
        "ec1_phone": "+16175550142",
        "ec1_informed": "not_yet",
        "add_second": "no",
    }
    session = IntakeSession(SessionState("t-1", "u-1", answers=old), NOW)
    roles = {c.role: c for c in session.contacts()}
    assert roles["self"].phone == "+12075550188" and roles["self"].email is None
    assert roles["emergency"].name == "Ana" and roles["emergency"].email is None
    # Asked now, so the conversation isn't finished until both emails are given.
    assert session.current() == "self_email"
    assert not session.is_complete()


@pytest.mark.parametrize(
    "answer, miles",
    [("under_2", 1.0), ("2_5", 3.5), ("5_8", 6.5), ("8_12", 10.0), ("over_12", 12.0)],
)
def test_recent_miles_use_the_middle_of_the_range(answer, miles):
    """Supriya, #29: the top of the range overrated fitness. A beginner who walked 2 flat miles
    and picked "2-5 miles" must not count as 5."""
    from agents.intake.questions import RECENT_CLIMB, RECENT_MILES

    assert RECENT_MILES[answer] == miles
    assert RECENT_CLIMB["long"] == 1500 and RECENT_CLIMB["big"] == 2000


def test_answers_use_the_shared_formats_and_their_values():
    """Intake returns the shared formats from schemas/ (#4), and every choice it offers is a
    value those formats accept, so nothing needs translating."""
    from typing import get_args

    import schemas
    from agents.intake.questions import BY_ID, RELATIONSHIPS
    from agents.intake.session import IntakeSession, SessionState
    from schemas.contact import Relationship
    from schemas.user_profile import Experience, FitnessLevel

    session = IntakeSession(SessionState("t", "u"), NOW)
    assert {c.value for c in RELATIONSHIPS(session.ctx)} == set(get_args(Relationship))
    for qid, shared in (("experience", Experience), ("fitness", FitnessLevel)):
        offered = {c.value for c in BY_ID[qid].choice_list(session.ctx)}
        assert offered == set(get_args(shared)), qid

    r = run(make(), WATCH_TRIP)
    assert isinstance(r.profile, schemas.UserProfile)
    assert isinstance(r.watch, schemas.Watch)
    assert all(isinstance(c, schemas.Contact) for c in r.contacts)
    assert r.watch.schema_version == schemas.base.SCHEMA_VERSION  # whatever is current

    trip = [
        (q, "Spouse or partner" if q == "ec1_relationship" else v)
        for q, v in WATCH_TRIP
    ]
    r = run(make(), trip)
    roles = {c.role: c for c in r.contacts}
    assert roles["emergency"].relationship == "partner"
    assert roles["self"].informed is False  # always true or false, never empty


def test_tent_campers_never_see_the_length_question():
    trip = [
        (q, "A tent" if q == "sleeping" else v)
        for q, v in WATCH_TRIP
        if q != "vehicle_length"
    ]
    r = run(make(), trip)
    assert r.watch.filters.vehicle_length_ft is None
    assert r.watch.filters.equipment == ("Tent", "SMALL TENT", "LARGE TENT OVER 9X12`")
    assert "TENT ONLY NONELECTRIC" in r.watch.filters.site_types


def test_question_count_matches_the_doc():
    asked = len(WATCH_TRIP) + 1  # + review screen
    assert asked == 23  # QUESTIONS.md: 23 at most (22 for tent campers)


def test_the_accessible_checkbox_and_either_campground():
    agent = make()
    trip = [
        (
            q,
            {"campgrounds": "Either one is fine", "sleeping": "tent, accessible"}.get(
                q, v
            ),
        )
        for q, v in WATCH_TRIP
        if q != "vehicle_length"
    ]
    r = run(agent, trip)
    assert r.watch.campground_ids == (232447, 232449)
    assert r.watch.filters.accessible is True
    assert r.watch.nickname == "Upper Pines or North Pines, Jun 10–13"


def test_a_one_night_trip_does_not_ask_fewest_nights():
    trip = [
        (q, "2027-06-11" if q == "leave" else v)
        for q, v in WATCH_TRIP
        if q != "min_nights"
    ]
    r = run(make(), trip)
    assert r.watch.min_nights == 1


# ---- changing one answer never loses the others ------------------------------------------
def answered(agent: IntakeAgent, trip="t-1") -> dict:
    return agent.store.get(trip)["answers"]


def test_changing_the_park_only_reasks_the_campground():
    agent = make()
    r = run(agent, WATCH_TRIP)
    before = answered(agent)

    r = agent.handle("t-1", "change park")
    assert current(r) == "park"
    r = agent.handle("t-1", "Acadia National Park")
    assert current(r) == "campgrounds"  # Yosemite campgrounds don't fit Acadia
    assert "ask again" in r.reply
    after = answered(agent)
    assert "campgrounds" not in after
    for key in before.keys() - {"park", "campgrounds"}:
        assert after[key] == before[key], key  # everything else kept

    r = agent.handle("t-1", "Blackwoods")
    assert current(r) == "review"  # straight back to the review: nothing else re-asked
    r = agent.handle("t-1", "save")
    assert r.complete and r.watch.campground_ids == (232508,)
    assert r.watch.quiet_hours.timezone == "America/New_York"


def test_shorter_dates_reask_only_fewest_nights_when_it_no_longer_fits():
    agent = make()
    run(agent, [(q, "3" if q == "min_nights" else v) for q, v in WATCH_TRIP])
    agent.handle("t-1", "change leave")
    r = agent.handle("t-1", "2027-06-12")  # 2 nights now; "3 nights" doesn't fit
    assert current(r) == "min_nights"
    assert set(answered(agent)) >= {"people", "sleeping", "ec1_phone", "self_email"}


def test_dates_that_still_fit_keep_fewest_nights():
    agent = make()
    run(agent, WATCH_TRIP)  # min_nights = 2
    agent.handle("t-1", "change leave")
    r = agent.handle("t-1", "2027-06-14")  # 4 nights; 2 still fits
    assert current(r) == "review"
    assert answered(agent)["min_nights"] == 2


def test_hidden_answers_are_kept_and_come_back():
    agent = make()
    run(agent, WATCH_TRIP)
    agent.handle("t-1", "change sleeping")
    r = agent.handle("t-1", "A tent")
    assert current(r) == "review"
    assert answered(agent)["vehicle_length"] == "25_30"  # hidden, not deleted
    assert "Vehicle length" not in r.question.text  # not shown or used for a tent
    assert "change vehicle_length" not in [c.value for c in r.question.choices]

    agent.handle("t-1", "change sleeping")
    r = agent.handle("t-1", "An RV or motorhome")
    assert current(r) == "review"  # the old length answer comes back without asking
    r = agent.handle("t-1", "save")
    assert r.watch.filters.vehicle_length_ft == 30


def test_changing_from_the_review_screen_needs_confirming_again():
    agent = make()
    r = run(agent, WATCH_TRIP)
    assert r.complete
    r = agent.handle("t-1", "change people")
    assert not r.complete and current(r) == "people"
    r = agent.handle("t-1", "2")
    assert current(r) == "review" and not r.complete
    r = agent.handle("t-1", "save")
    assert r.complete and r.watch.filters.min_people == 2


def test_review_screen_change_buttons_work():
    agent = make()
    r = run(agent, WATCH_TRIP, save=False)
    values = [c.value for c in r.question.choices]
    assert values[0] == "save" and "change people" in values
    r = agent.handle("t-1", "change people")
    assert current(r) == "people"


def test_settings_with_defaults_can_be_changed():
    agent = make()
    run(agent, WATCH_TRIP)
    agent.handle("t-1", "change night_alerts")
    r = agent.handle("t-1", "Yes, text me anytime. Openings go fast.")
    assert current(r) == "review"
    agent.handle("t-1", "change nickname")
    r = agent.handle("t-1", "June pines trip")
    r = agent.handle("t-1", "save")
    assert r.watch.quiet_hours is None and r.watch.nickname == "June pines trip"


# ---- checks -----------------------------------------------------------------------------
def at(agent: IntakeAgent, upto: str):
    """Drive the conversation up to (not including) question `upto`."""
    r = agent.handle("t-1", "hello")
    for qid, value in WATCH_TRIP:
        if qid == upto:
            return r
        r = agent.handle("t-1", value)
    raise AssertionError(upto)


@pytest.mark.parametrize(
    "upto, bad, words",
    [
        ("arrive", "2026-11-01", "after today"),
        ("leave", "2027-06-10", "after you arrive"),
        ("leave", "2027-06-15", "up to 4 nights"),
        ("people", "7", "pick one of the choices"),
        ("self_phone", "555 0123", "US mobile"),
        ("self_phone", "123 456 7890", "US mobile"),
        ("self_email", "maya.example.com", "email"),
        ("ec1_phone", "207-555-0123", "your own number"),
        ("ec1_relationship", "neighbour", "pick one of the choices"),
    ],
)
def test_a_bad_answer_is_explained_and_asked_again(upto, bad, words):
    agent = make()
    at(agent, upto)
    r = agent.handle("t-1", bad)
    assert current(r) == upto
    assert words.lower() in r.reply.lower()


def test_a_closed_campground_is_refused_and_says_when_it_reopens():
    agent = make()
    at(agent, "campgrounds")
    agent.handle("t-1", "North Pines")
    r = agent.handle("t-1", "2027-01-15")
    assert current(r) == "arrive"
    assert "closed" in r.reply and "Apr 22, 2027" in r.reply


def test_an_unannounced_season_is_kept_with_a_warning():
    agent = make()
    at(agent, "campgrounds")
    agent.handle("t-1", "North Pines")
    # After the next closure starts, which the park hasn't announced yet.
    r = agent.handle("t-1", "2027-10-30")
    assert current(r) == "leave"
    assert any("hasn't announced" in w for w in r.warnings)


def test_a_season_problem_on_one_campground_only_warns():
    agent = make()
    at(agent, "campgrounds")
    agent.handle("t-1", "Either one is fine")
    r = agent.handle("t-1", "2027-01-15")  # North Pines closed, Upper Pines open
    assert current(r) == "leave"
    assert any("North Pines is closed" in w for w in r.warnings)


def test_peak_season_reminder_counts_the_whole_park():
    agent = make()
    at(agent, "leave")
    r = agent.handle("t-1", "2027-06-13")
    assert "Yosemite Valley and Wawona" in r.reply


def test_a_year_without_peak_dates_is_treated_as_peak():
    """Peak dates are only in the data for 2027 (Hussain, #29). A 2028 summer trip must get
    the cautious peak-season answer, not be treated as off-peak."""
    from agents.intake.data import campgrounds

    upper = campgrounds()[232447]
    assert upper.in_peak(date(2027, 7, 4)) is True
    assert upper.in_peak(date(2027, 12, 1)) is False
    assert upper.in_peak(date(2028, 7, 4)) is None  # not in the data

    agent = make()
    at(agent, "arrive")
    agent.handle("t-1", "2028-07-04")
    r = agent.handle("t-1", "2028-07-07")
    assert current(r) == "min_nights"
    assert "Yosemite Valley and Wawona" in r.reply  # peak reminder shown


def test_the_second_contact_cannot_repeat_the_first():
    agent = make()
    r = agent.handle("t-1", "hello")
    for qid, value in WATCH_TRIP:
        if qid == "add_second":
            break
        r = agent.handle("t-1", value)
    agent.handle("t-1", "yes")
    agent.handle("t-1", "Jo")
    agent.handle("t-1", "sibling")
    r = agent.handle("t-1", "415 555 0199")
    assert current(r) == "ec2_phone" and "first contact" in r.reply


def test_two_emergency_contacts_at_most():
    agent = make()
    trip = [(q, "yes" if q == "add_second" else v) for q, v in WATCH_TRIP] + [
        ("ec2_name", "Jo"),
        ("ec2_relationship", "sibling"),
        ("ec2_phone", "312 555 0177"),
        ("ec2_email", "jo@example.com"),
        ("ec2_informed", "yes"),
    ]
    r = run(agent, trip)
    assert [c.role for c in r.contacts].count("emergency") == 2


def test_one_emergency_contact_is_required():
    agent = make()
    r = agent.handle("t-1", "hello")
    for qid, value in WATCH_TRIP:
        if qid == "ec1_name":
            break
        r = agent.handle("t-1", value)
    # There's no skip, so the review screen can't be reached without a contact.
    assert current(r) == "ec1_name"
    r = agent.handle("t-1", "save")
    assert current(r) == "ec1_relationship"  # "save" is just taken as a name here
    assert r.complete is False


def test_the_trip_name_cannot_hold_names_or_numbers():
    agent = make()
    run(agent, WATCH_TRIP)
    agent.handle("t-1", "change nickname")
    for bad in ("Maya's trip", "call 2075550123", "sam@example.com"):
        r = agent.handle("t-1", bad)
        assert current(r) == "nickname" and "leave names" in r.reply


# ---- fitness band shown on the review screen (Supriya's rule) ---------------------------
@pytest.mark.parametrize(
    "fitness, experience, miles, climb, expected",
    [
        ("beginner", "weekly", "under_2", "flat", "easy hikes"),
        ("beginner", "rarely", "none", None, "easy hikes"),  # beginners stay at 50
        ("very_good", "weekly", "none", None, "any difficulty"),
        ("very_good", "rarely", "none", None, "up to hard"),  # one step down: 200
        (
            "moderate",
            "monthly",
            "8_12",
            "long",
            "up to moderately hard",
        ),  # strong recent: up 1
        ("good", "rarely", "2_5", "small", "up to moderate"),  # rarely: down one
        ("good", "weekly", "over_12", "big", "up to hard"),  # up one; never to no limit
    ],
)
def test_the_review_screen_shows_the_safety_band(
    fitness, experience, miles, climb, expected
):
    swap = {"fitness": fitness, "experience": experience, "recent_miles": miles}
    trip = [
        (q, swap.get(q, v))
        for q, v in WATCH_TRIP
        if not (q == "recent_climb" and not climb)
    ]
    trip = [(q, climb if q == "recent_climb" else v) for q, v in trip]
    r = run(make(), trip, save=False)
    assert expected in r.question.text


# ---- memory: the state is plain JSON and picks up after a restart -----------------------
def test_a_restart_resumes_at_the_next_unanswered_question():
    store = InMemoryStore()
    first = IntakeAgent(store=store, clock=lambda: NOW)
    first.handle("t-1", "hello")
    for _, value in WATCH_TRIP[:6]:
        first.handle("t-1", value)
    json.dumps(store.get("t-1"))  # plain JSON only

    again = IntakeAgent(store=store, clock=lambda: NOW)  # e.g. after a server restart
    r = again.handle("t-1", "2")
    assert current(r) == "people"


def test_two_trips_do_not_share_answers():
    agent = make()
    agent.handle("t-1", "hello")
    agent.handle("t-1", "Maya")
    r = agent.handle("t-2", "hello")
    assert current(r) == "name"


def test_a_structured_answer_from_the_app():
    agent = make()
    at(agent, "sleeping")
    r = agent.answer("t-1", "sleeping", {"sleep": "fifth_wheel", "accessible": True})
    assert current(r) == "vehicle_length"
    r = agent.answer("t-1", "people", "2")  # not the question on screen
    assert current(r) == "vehicle_length" and "question on screen" in r.reply
