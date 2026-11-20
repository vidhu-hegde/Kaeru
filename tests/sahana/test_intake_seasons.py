"""Campground.season_on: winter closures repeat each year, short storm closures don't.

The campgrounds are built by hand so these tests don't depend on what the weekly data
refresh has put in data/clean/campgrounds.csv.
"""

from datetime import date

import pytest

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
