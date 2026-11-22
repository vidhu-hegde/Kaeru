"""Campground.season_on: winter closures repeat each year, short storm closures don't, and a
closure with no reopening date is never "open".

The campgrounds are built by hand (or changed in the test) so these tests don't depend on
what the weekly data refresh has put in data/clean/campgrounds.csv.
"""

from dataclasses import replace
from datetime import UTC, date, datetime

import pytest

from agents.intake import IntakeAgent, data, questions
from agents.intake.data import Campground


def campground(closed_from: date | None, closed_to: date | None) -> Campground:
    return Campground(
        campground_id=1,
        name="Test Pines",
        park_code="yose",
        closed_from=closed_from,
        closed_to=closed_to,
        peak_nights=7,
        peak_start=date(2027, 5, 1),
        peak_end=date(2027, 9, 15),
        peak_scope="valley_and_wawona",
        year_nights=30,
        max_people=6,
    )


# Upper Pines in the Nov 2026 refresh: open all year, closed for a storm Nov 18-20.
STORM = campground(date(2026, 11, 18), date(2026, 11, 20))
# North Pines: closed for the winter.
WINTER = campground(date(2026, 10, 26), date(2027, 4, 21))


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2026, 11, 17), "open"),  # the day before
        (date(2026, 11, 18), "closed"),
        (date(2026, 11, 20), "closed"),
        (date(2026, 11, 21), "open"),  # the day after
        (date(2027, 11, 18), "open"),  # same dates a year later: not a season
        (date(2028, 6, 1), "open"),
    ],
)
def test_a_storm_closure_is_closed_only_on_its_own_dates(
    day: date, season: str
) -> None:
    assert STORM.season_on(day) == season


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2026, 10, 25), "open"),
        (date(2026, 10, 26), "closed"),
        (date(2027, 4, 21), "closed"),
        (date(2027, 4, 22), "open"),  # reopens
        (date(2027, 10, 26), "unknown"),  # next winter, not announced yet
        (date(2028, 1, 15), "unknown"),
        (date(2028, 7, 1), "unknown"),  # two seasons out
    ],
)
def test_a_winter_closure_repeats_each_year(day: date, season: str) -> None:
    assert WINTER.season_on(day) == season


def test_a_29_day_closure_is_a_one_off_and_30_days_is_a_season() -> None:
    one_off = campground(date(2027, 1, 1), date(2027, 1, 29))
    seasonal = campground(date(2027, 1, 1), date(2027, 1, 30))
    assert one_off.season_on(date(2028, 1, 10)) == "open"
    assert seasonal.season_on(date(2028, 1, 10)) == "unknown"


def test_no_closure_is_open() -> None:
    assert campground(None, None).season_on(date(2027, 11, 18)) == "open"


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2026, 11, 30), "open"),  # before it starts
        (date(2026, 12, 1), "closed"),
        (date(2026, 12, 10), "closed"),
        (date(2027, 12, 10), "closed"),  # still no reopening date: never "open"
    ],
)
def test_a_closure_with_no_reopening_date_is_closed_from_its_start(
    day: date, season: str
) -> None:
    assert campground(date(2026, 12, 1), None).season_on(day) == season


# ---- what the user is told (Intake Q5, arrival date) ---------------------------------------
NOW = datetime(2026, 11, 12, 15, 0, tzinfo=UTC)
UP_TO_ARRIVAL = [
    ("name", "Maya"),
    ("park", "Yosemite National Park"),
    ("has_booking", "no"),
]


def ask_arrival(monkeypatch: pytest.MonkeyPatch, closed_to: date | None, choice: str):
    """North Pines closed from Dec 1, 2026 until `closed_to`; the user picks `choice` and
    arrives on Dec 10, 2026."""
    real = data.campgrounds()
    north = next(c for c in real.values() if c.name == "North Pines")
    changed = {
        **real,
        north.campground_id: replace(
            north, closed_from=date(2026, 12, 1), closed_to=closed_to
        ),
    }
    monkeypatch.setattr(questions, "campgrounds", lambda: changed)
    agent = IntakeAgent(clock=lambda: NOW)
    r = agent.handle("t-1", "hello")
    for qid, value in UP_TO_ARRIVAL:
        assert r.question is not None and r.question.id == qid, (qid, r.reply)
        r = agent.handle("t-1", value)
    assert r.question is not None and r.question.id == "campgrounds"
    agent.handle("t-1", choice)
    return agent.handle("t-1", "2026-12-10")


def test_no_reopening_date_refuses_the_day_without_making_one_up(monkeypatch):
    r = ask_arrival(monkeypatch, None, "North Pines")
    assert r.question is not None and r.question.id == "arrive"  # asked again
    assert "North Pines is closed on Dec 10" in r.reply
    assert "hasn't said when it reopens" in r.reply
    assert "reopens on" not in r.reply


def test_a_reopening_date_is_still_given_when_there_is_one(monkeypatch):
    r = ask_arrival(monkeypatch, date(2027, 4, 21), "North Pines")
    assert "It reopens on Apr 22, 2027" in r.reply


# ---- every announced closure, not only the next one (#94) --------------------------------------
# Hussain's case on #88: a short storm closure announced before the winter one. The next
# closure in campgrounds.csv is the storm; campground_closures.csv lists both.
SEP_STORM = (date(2027, 9, 10), date(2027, 9, 12))
WINTER_27 = (date(2027, 10, 22), date(2028, 5, 2))
STORM_THEN_WINTER = replace(campground(*SEP_STORM), closures=(SEP_STORM, WINTER_27))


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2027, 9, 11), "closed"),  # the storm
        (date(2027, 10, 1), "open"),  # between the two
        (
            date(2027, 12, 10),
            "closed",
        ),  # the winter: was "open" with only the storm known
        (date(2028, 5, 3), "open"),  # reopens
        (date(2028, 10, 22), "unknown"),  # the next winter, not announced yet
    ],
)
def test_a_storm_before_the_winter_cannot_make_the_winter_look_open(
    day: date, season: str
) -> None:
    assert STORM_THEN_WINTER.season_on(day) == season


def test_without_the_closures_file_only_the_next_closure_is_known() -> None:
    # What #94 fixes: with the storm alone, December looked open.
    assert campground(*SEP_STORM).season_on(date(2027, 12, 10)) == "open"


def test_the_reopening_day_follows_back_to_back_closures() -> None:
    assert STORM_THEN_WINTER.reopens_on(date(2027, 12, 10)) == date(2028, 5, 3)
    assert STORM_THEN_WINTER.reopens_on(date(2027, 9, 11)) == date(2027, 9, 13)
    back_to_back = replace(
        campground(None, None),
        closures=(
            (date(2027, 1, 1), date(2027, 1, 10)),
            (date(2027, 1, 11), date(2027, 2, 1)),
        ),
    )
    assert back_to_back.reopens_on(date(2027, 1, 5)) == date(2027, 2, 2)
    no_end = replace(
        campground(None, None),
        closures=((date(2027, 1, 1), date(2027, 1, 10)), (date(2027, 1, 11), None)),
    )
    assert no_end.reopens_on(date(2027, 1, 5)) is None  # never guessed


def test_the_real_closures_file_is_read() -> None:
    by_name = {c.name: c for c in data.campgrounds().values()}
    upper = by_name["Upper Pines"]
    assert (date(2026, 11, 18), date(2026, 11, 20)) in upper.closures
    assert upper.season_on(date(2026, 11, 19)) == "closed"
    assert upper.season_on(date(2026, 11, 21)) == "open"
    assert by_name["North Pines"].season_on(date(2026, 12, 10)) == "closed"


def test_intake_says_when_the_covering_closure_ends(monkeypatch) -> None:
    """Arriving in the winter of the storm-then-winter campground: refused, and the reopening
    date is the winter's end, not the storm's."""
    real = data.campgrounds()
    north = next(c for c in real.values() if c.name == "North Pines")
    changed = {
        **real,
        north.campground_id: replace(
            north,
            closed_from=SEP_STORM[0],
            closed_to=SEP_STORM[1],
            closures=(SEP_STORM, WINTER_27),
        ),
    }
    monkeypatch.setattr(questions, "campgrounds", lambda: changed)
    agent = IntakeAgent(clock=lambda: NOW)
    r = agent.handle("t-1", "hello")
    for _, value in UP_TO_ARRIVAL:
        r = agent.handle("t-1", value)
    agent.handle("t-1", "North Pines")
    r = agent.handle("t-1", "2027-12-10")
    assert r.question is not None and r.question.id == "arrive"  # asked again
    assert "North Pines is closed on Dec 10" in r.reply
    assert "It reopens on May 3, 2028" in r.reply


# ---- only the latest season decides "unknown" (review on #108) -------------------------------
# Hussain will keep an ended closure in the data for a year (#108), so last winter and the
# newly announced next winter can both be listed.
LAST_WINTER = (date(2026, 10, 26), date(2027, 4, 21))
NEXT_WINTER = (date(2027, 10, 26), date(2028, 4, 21))


@pytest.mark.parametrize(
    ("day", "season"),
    [
        (date(2027, 6, 1), "open"),  # between the two winters
        (date(2027, 12, 10), "closed"),  # next winter, announced
        (
            date(2028, 6, 1),
            "open",
        ),  # after next winter: was "unknown" because of last winter
        (date(2028, 10, 26), "unknown"),  # the winter after that: not announced yet
    ],
)
def test_last_winter_says_nothing_once_next_winter_is_announced(
    day: date, season: str
) -> None:
    both = replace(campground(None, None), closures=(LAST_WINTER, NEXT_WINTER))
    assert both.season_on(day) == season


def test_an_ended_winter_alone_still_makes_next_winter_unknown() -> None:
    """Hussain's gap on #108: after North Pines reopens, the ended winter is all we have."""
    only_last = replace(campground(None, None), closures=(LAST_WINTER,))
    assert only_last.season_on(date(2027, 6, 1)) == "open"
    assert only_last.season_on(date(2027, 12, 10)) == "unknown"
