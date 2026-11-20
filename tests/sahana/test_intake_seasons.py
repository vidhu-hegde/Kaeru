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
