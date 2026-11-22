"""Tests for the Planner fitness test (eval/planner_profiles/): 20 hikers x 4 trips.

The check must be independent of the Planner and Safety (which the Planner uses), so it can
catch a mistake in either. These tests make sure it agrees with Safety where it should, and
that it really flags a hike or day that is too hard (it is not a yes-machine).
"""

from __future__ import annotations

from datetime import date
from math import inf
from types import SimpleNamespace

import pytest

from agents.safety.rules import LADDER as SAFETY_LADDER
from agents.safety.rules import Profile, day_step, hike_step
from agents.safety.trails import difficulty_score, load_trails
from eval.planner_profiles import run as pp

DATA = pp.load()
TRAILS = load_trails()


def safety_profile(p):
    return Profile(p["fitness"], p["experience"], p["miles"], p["climb"])


# ---- the band and the scores agree with RULES.md and Safety -----------------------------------
def test_there_are_20_profiles_on_4_trips_covering_every_band():
    assert len(DATA["profiles"]) == 20 and len(DATA["trips"]) == 4
    bands = {p["band"] for p in DATA["profiles"]}
    assert bands == {50, 100, 150, 200, None}
    assert {t["park"] for t in DATA["trips"]} == {"yose", "acad"}


@pytest.mark.parametrize("p", DATA["profiles"], ids=lambda p: p["id"])
def test_the_band_matches_the_hand_worked_answer_and_safety(p):
    got = pp.band(p["fitness"], p["experience"], p["miles"], p["climb"])
    hand = inf if p["band"] is None else float(p["band"])
    assert got == hand, p["why"]
    assert got == SAFETY_LADDER[hike_step(safety_profile(p))]
    assert pp.day_band(got) == SAFETY_LADDER[day_step(safety_profile(p))]


def test_the_difficulty_matches_trails_csv_and_the_winter_walk():
    rows = pp.trail_rows()
    for trail_id, trail in TRAILS.items():
        for month in (1, 7):
            got = pp.shenandoah(*pp.miles_and_climb(rows[trail_id], month))
            assert got == pytest.approx(
                difficulty_score(*trail.miles_and_gain(month)), abs=0.01
            ), (trail_id, month)
    # RULES.md's example: Grizzly Giant in winter, no shuttle: 35 becomes about 98.
    grizzly = rows["yose-grizzly-giant"]
    assert round(pp.shenandoah(*pp.miles_and_climb(grizzly, 7))) == 35
    assert round(pp.shenandoah(*pp.miles_and_climb(grizzly, 1))) == 98


# ---- not a yes-machine -----------------------------------------------------------------------
def fake_plan(*days):
    """days: (date, [trail_id, ...]) pairs."""
    return SimpleNamespace(
        days=[
            SimpleNamespace(
                date=d, hikes=[SimpleNamespace(trail_id=t) for t in trail_ids]
            )
            for d, trail_ids in days
        ]
    )


ONE = {"profiles": [DATA["profiles"][0]], "trips": [DATA["trips"][0]]}  # P01, band 50


def test_a_hike_too_hard_for_the_hiker_is_caught():
    # Upper Yosemite Fall (210) for a beginner who rarely hikes: far above 50.
    report = pp.run(
        ONE,
        planner=lambda p, t: fake_plan(
            (date(2026, 12, 4), ["yose-mirror-lake", "yose-upper-yosemite-fall"])
        ),
    )
    assert report.hikes == 2 and report.fit == 1
    assert (
        len(report.too_hard) == 1 and "yose-upper-yosemite-fall" in report.too_hard[0]
    )
    assert not report.passed


def test_the_winter_walk_to_a_trailhead_counts():
    """Grizzly Giant is 35 in summer but about 98 in December (no shuttle): too hard for a
    50 band, even though trails.csv's plain score would say it fits."""
    report = pp.run(
        ONE,
        planner=lambda p, t: fake_plan((date(2026, 12, 4), ["yose-grizzly-giant"])),
    )
    assert report.fit == 0 and "yose-grizzly-giant" in report.too_hard[0]


def test_a_day_that_adds_up_too_hard_is_caught():
    easy = [
        t
        for t in ("yose-mirror-lake", "yose-lower-yosemite-fall", "yose-cooks-meadow")
        if difficulty_score(*TRAILS[t].miles_and_gain(12)) <= 50
    ]
    report = pp.run(
        ONE,
        planner=lambda p, t: fake_plan(
            (date(2026, 12, 4), easy + ["yose-valley-loop-half"])
        ),
    )
    assert report.days_over, (
        "four hikes in one day add up past the beginner's day limit"
    )


def test_a_trip_with_no_plan_fails_the_test():
    report = pp.run(ONE, planner=lambda p, t: None)
    assert report.no_plan == ["P01 yose-dec"] and not report.passed


def test_ninety_percent_is_the_line():
    report = pp.run(
        ONE,
        planner=lambda p, t: fake_plan(
            (date(2026, 12, 4), ["yose-mirror-lake"] * 9 + ["yose-upper-yosemite-fall"])
        ),
    )
    assert report.share == pytest.approx(0.9) and report.passed
    report = pp.run(
        ONE,
        planner=lambda p, t: fake_plan(
            (
                date(2026, 12, 4),
                ["yose-mirror-lake"] * 8 + ["yose-upper-yosemite-fall"] * 2,
            )
        ),
    )
    assert report.share == pytest.approx(0.8) and not report.passed


# ---- the real run ----------------------------------------------------------------------------
def test_the_real_planner_meets_the_target_on_all_80_plans():
    report = pp.run()
    assert report.plans == 80 and not report.no_plan
    assert report.share >= pp.TARGET, report.too_hard
    assert not report.days_over


def test_the_weather_says_it_is_typical_not_a_forecast():
    now = pp.datetime(2026, 12, 2, 12, tzinfo=pp.UTC)
    cond = pp.typical_conditions("yose", date(2026, 12, 3), now)
    assert "not a forecast" in cond.field_provenance["temp_high_f"].source
    assert "set calm" in cond.field_provenance["wind_mph"].source
    assert cond.temp_high_f == 45.9  # NOAA normal for December in Yosemite Valley
    assert cond.sunrise.date() == date(2026, 12, 3)


def test_the_table_lists_every_profile_and_the_target():
    report = pp.run()
    text = pp.render(report)
    assert all(f"| {p['id']} |" in text for p in DATA["profiles"])
    assert "Target: at least 90% of hikes within the band: MET" in text
