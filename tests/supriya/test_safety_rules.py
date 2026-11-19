"""Unit tests for each safety rule, with small made-up trails (no data files needed).

Each rule gets a case on each side of its threshold. These also cover the three rule
branches the 40 test trips don't (see PR #10): heat at 103 F on a short hike, an iron-rung
trail for someone who rarely hikes, and a closure that has already ended.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from agents.safety import rules
from agents.safety.checker import SafetyCheck, check_plan
from agents.safety.explain import explain, explain_result, warnings_text
from agents.safety.plan import Closure, Conditions, Hike, HikeDay, Provenance
from agents.safety.rules import Profile, RuleResult
from agents.safety.trails import Trail, difficulty_score

TZ = timezone(timedelta(hours=-7))
DAY = date(2027, 7, 15)
CHECKED = datetime(2027, 7, 13, 8, tzinfo=TZ)

GOOD = Profile("good", "monthly", 8, 800)
BEGINNER = Profile("beginner", "few_per_year", 2, 300)
MODERATE = Profile("moderate", "few_per_year", 5, 800)
VERY_GOOD = Profile("very_good", "weekly", 12, 3000)

FLAT = Trail("t-flat", "Flat walk", "yose", 2.0, 100, 4000, False, False, False)
DOME = replace(FLAT, trail_id="t-dome", storm_exposure=True, max_elevation_ft=8121)
CLIFF = replace(FLAT, trail_id="t-cliff", cliff_exposure=True)
RUNGS = replace(FLAT, trail_id="t-rungs", technical=True, cliff_exposure=True)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 7, 15, hour, minute, tzinfo=TZ)


def cond(**kw: object) -> Conditions:
    base: dict[str, object] = {
        "park_code": "yose",
        "date": DAY,
        "temp_high_f": 78,
        "temp_low_f": 52,
        "precip_chance_pct": 10,
        "wind_mph": 8,
        "sunrise": at(5, 50),
        "sunset": at(20, 20),
        "field_provenance": {
            "temp_high_f": Provenance("test", CHECKED - timedelta(hours=1))
        },
    }
    base.update(kw)
    return Conditions(**base)  # type: ignore[arg-type]


def hike(
    trail_id: str = "t-flat", start: datetime | None = None, minutes: int = 90
) -> Hike:
    s = start or at(9)
    return Hike(trail_id, s, s + timedelta(minutes=minutes), minutes)


# ---- daylight_buffer -------------------------------------------------------------------
def test_daylight_exactly_60_minutes_passes() -> None:
    h = hike(start=at(17, 50), minutes=90)  # back 19:20, sunset 20:20
    assert rules.daylight_buffer(h, cond()).passed


def test_daylight_59_minutes_flags() -> None:
    h = hike(start=at(17, 51), minutes=90)
    r = rules.daylight_buffer(h, cond())
    assert not r.passed and r.values["return_minutes_before_sunset"] == 59


def test_start_before_sunrise_flags() -> None:
    assert not rules.daylight_buffer(hike(start=at(5, 49)), cond()).passed


# ---- storm_window ----------------------------------------------------------------------
def test_storm_alert_flags_even_sheltered_trail() -> None:
    r = rules.storm_window(FLAT, cond(nws_alerts=("Flash Flood Watch issued 2 pm",)))
    assert not r.passed and r.values["matched_alert"] == "Flash Flood Watch"


def test_other_alerts_do_not_flag() -> None:
    assert rules.storm_window(FLAT, cond(nws_alerts=("Air Quality Alert",))).passed


@pytest.mark.parametrize(("pct", "passed"), [(39, True), (40, False)])
def test_rain_on_exposed_trail(pct: int, passed: bool) -> None:
    assert rules.storm_window(DOME, cond(precip_chance_pct=pct)).passed is passed


def test_rain_on_sheltered_trail_passes() -> None:
    assert rules.storm_window(FLAT, cond(precip_chance_pct=90)).passed


# ---- fitness ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("profile", "hike_limit", "day_limit"),
    [
        (BEGINNER, 50, 100),
        (MODERATE, 100, 150),
        (GOOD, 150, 200),
        (VERY_GOOD, float("inf"), float("inf")),
        (Profile("good", "rarely"), 100, 150),  # rarely: one step down
        (Profile("beginner", "rarely"), 50, 100),  # can't go below the bottom
        (Profile("very_good", "rarely"), 200, 200),  # down to 200; a day stays 200
        (Profile("moderate", "few_per_year", 12, 2000), 150, 200),  # strong recent hike
        (Profile("good", "monthly", 12, 3000), 200, 200),  # up to 200, never "no limit"
        (Profile("good", "monthly", None, 2000), 150, 200),  # missing answer: no change
    ],
)
def test_fitness_ladder(profile: Profile, hike_limit: float, day_limit: float) -> None:
    assert rules.LADDER[rules.hike_step(profile)] == hike_limit
    assert rules.LADDER[rules.day_step(profile)] == day_limit


def test_difficulty_score_matches_nps_formula() -> None:
    assert difficulty_score(8, 2000) == pytest.approx(178.9, abs=0.1)


def test_fitness_per_hike_edge() -> None:
    # 50 exactly passes for a beginner; just above flags.
    at_50 = replace(
        FLAT, distance_miles=1.25, elevation_gain_ft=1000
    )  # sqrt(2500) = 50
    above = replace(at_50, elevation_gain_ft=1001)
    assert rules.fitness_per_hike(at_50, DAY, BEGINNER).passed
    assert not rules.fitness_per_hike(above, DAY, BEGINNER).passed


def test_access_extra_walk_counts_in_its_months() -> None:
    grove = replace(
        FLAT,
        distance_miles=1.87,
        elevation_gain_ft=322,
        access_extra_months=frozenset({12}),
        access_extra_miles=4.0,
        access_extra_gain_ft=500,
    )
    summer = rules.fitness_per_hike(grove, DAY, BEGINNER)
    winter = rules.fitness_per_hike(grove, date(2026, 12, 3), BEGINNER)
    assert summer.passed and summer.values["difficulty_score"] == pytest.approx(
        34.7, abs=0.1
    )
    assert not winter.passed and winter.values["difficulty_score"] == pytest.approx(
        98.2, abs=0.1
    )


def test_fitness_per_day_adds_hikes() -> None:
    easy = replace(FLAT, distance_miles=3.0, elevation_gain_ft=400)  # score 49
    assert rules.fitness_per_hike(easy, DAY, BEGINNER).passed
    r = rules.fitness_per_day([easy, easy, easy], DAY, BEGINNER)  # 9 mi, 1200 ft -> 147
    assert not r.passed and r.values["day_band_max"] == 100


# ---- technical_trail -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("profile", "pct", "passed"),
    [
        (GOOD, 10, True),
        (GOOD, 29, True),
        (GOOD, 30, False),  # wet rock
        (MODERATE, 10, False),
        (BEGINNER, 10, False),
        (Profile("good", "rarely"), 10, False),  # gap 2 from PR #10: rarely hikes
        (Profile("very_good", "rarely"), 10, False),
    ],
)
def test_technical_trail(profile: Profile, pct: int, passed: bool) -> None:
    assert (
        rules.technical_trail(RUNGS, cond(precip_chance_pct=pct), profile).passed
        is passed
    )


def test_non_technical_trail_always_passes() -> None:
    assert rules.technical_trail(FLAT, cond(precip_chance_pct=90), BEGINNER).passed


# ---- closure ---------------------------------------------------------------------------
def _closure(**kw: object) -> Closure:
    base: dict[str, object] = {
        "kind": "trail",
        "name": "Flat walk",
        "status": "Closed",
        "trail_id": "t-flat",
    }
    base.update(kw)
    return Closure(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("closure", "passed"),
    [
        (_closure(starts_on=date(2027, 7, 1)), False),  # open-ended
        (_closure(starts_on=date(2027, 7, 15), ends_on=date(2027, 7, 15)), False),
        (
            _closure(starts_on=date(2027, 6, 1), ends_on=date(2027, 7, 14)),
            True,
        ),  # gap 3: ended
        (_closure(starts_on=date(2027, 7, 16)), True),  # not started yet
        (
            _closure(trail_id="t-other", starts_on=date(2027, 7, 1)),
            True,
        ),  # another trail
        (
            _closure(kind="road", trail_id=None),
            True,
        ),  # a road with no trail never blocks
    ],
)
def test_closure(closure: Closure, passed: bool) -> None:
    assert rules.closure(hike(), DAY, cond(closures=(closure,))).passed is passed


# ---- season and icy --------------------------------------------------------------------
def test_season_closed_and_uncertain_months_flag() -> None:
    road = replace(
        FLAT, closed_months=frozenset({12}), uncertain_months=frozenset({11})
    )
    assert not rules.season(road, date(2026, 12, 3)).passed
    assert not rules.season(road, date(2027, 11, 10)).passed
    assert rules.season(road, DAY).passed


@pytest.mark.parametrize(
    ("trail", "profile", "passed"),
    [
        # Ice without a cliff edge passes for everyone, with a warning (Nov 12 change).
        (FLAT, GOOD, True),
        (FLAT, BEGINNER, True),
        (FLAT, Profile("good", "rarely"), True),
        # Ice next to a cliff edge flags for everyone.
        (CLIFF, VERY_GOOD, False),
        (CLIFF, BEGINNER, False),
    ],
)
def test_icy(trail: Trail, profile: Profile, passed: bool) -> None:
    icy_trail = replace(trail, icy_months=frozenset({12}))
    result = rules.icy(icy_trail, date(2026, 12, 3), profile)
    assert result.passed is passed
    # A pass in an icy month always carries the footing warning; a flag never does.
    assert ("warning" in result.values) is passed
    july = rules.icy(icy_trail, DAY, profile)  # July: not icy
    assert july.passed
    assert "warning" not in july.values


# ---- heat, wind, altitude, tide --------------------------------------------------------
@pytest.mark.parametrize(
    ("temp", "minutes", "passed"),
    [
        (89, 240, True),
        (90, 120, True),
        (90, 121, False),
        (102, 30, True),
        (103, 30, False),  # gap 1 from PR #10: very hot, even a short walk
    ],
)
def test_heat(temp: float, minutes: int, passed: bool) -> None:
    assert rules.heat(hike(minutes=minutes), cond(temp_high_f=temp)).passed is passed


@pytest.mark.parametrize(
    ("trail", "mph", "passed"),
    [(CLIFF, 29, True), (CLIFF, 30, False), (DOME, 30, False), (FLAT, 50, True)],
)
def test_wind(trail: Trail, mph: float, passed: bool) -> None:
    assert rules.wind(trail, cond(wind_mph=mph)).passed is passed


def test_altitude_beginners_only() -> None:
    assert not rules.altitude(DOME, BEGINNER).passed
    assert rules.altitude(DOME, MODERATE).passed
    assert rules.altitude(replace(DOME, max_elevation_ft=7999), BEGINNER).passed


# Bar Island on demo day: NOAA low tide 12:19 pm, so the bar is safe 10:49 am to 1:49 pm.
EST = timezone(timedelta(hours=-5))
BAR = replace(
    FLAT,
    trail_id="acad-bar-island",
    park_code="acad",
    needs_low_tide=True,
    tide_window_hours=1.5,
)


def bar_hike(
    start: tuple[int, int], back: tuple[int, int], day: date = date(2026, 12, 3)
):
    s = datetime(day.year, day.month, day.day, *start, tzinfo=EST)
    e = datetime(day.year, day.month, day.day, *back, tzinfo=EST)
    return Hike("acad-bar-island", s, e, int((e - s).total_seconds() // 60))


def test_tide_passes_inside_the_low_tide_window() -> None:
    r = rules.tide(BAR, bar_hike((11, 0), (12, 15)))
    assert r.passed and r.values["tide_window_known"] == 1
    assert r.values["low_tide_at"] == "2026-12-03T12:19:00-05:00"
    assert r.values["window_start"] == "2026-12-03T10:49:00-05:00"
    assert r.values["window_end"] == "2026-12-03T13:49:00-05:00"
    assert "NOAA" in str(r.values["source"]) and r.values["fetched_at"]


@pytest.mark.parametrize(
    ("start", "back"),
    [
        ((10, 30), (11, 45)),  # leaves before the bar is uncovered
        ((13, 0), (14, 0)),  # comes back after it floods again
        ((10, 49), (13, 50)),  # one minute too late
    ],
)
def test_tide_flags_a_hike_that_does_not_fit(start, back) -> None:
    r = rules.tide(BAR, bar_hike(start, back))
    assert not r.passed and r.values["tide_window_known"] == 1
    # Only that day's window, not the night ones from the day before or after.
    assert r.values["windows"] == "2026-12-03T10:49:00-05:00/2026-12-03T13:49:00-05:00"


def test_tide_just_fits_the_edges() -> None:
    assert rules.tide(BAR, bar_hike((10, 49), (13, 49))).passed


def test_tide_unknown_date_or_no_times_is_flagged() -> None:
    far = rules.tide(BAR, bar_hike((11, 0), (12, 0), date(2030, 1, 5)))
    assert not far.passed and far.values["tide_window_known"] == 0
    assert "2030-01-05" in str(far.values["tide_unknown"])
    assert not rules.tide(BAR).passed  # no hike times (the Planner's quick check)


def test_tide_does_not_touch_other_trails() -> None:
    assert rules.tide(FLAT).passed
    assert rules.tide(FLAT, hike()).passed


def test_tide_explanation_gives_the_safe_window() -> None:
    r = rules.tide(BAR, bar_hike((9, 0), (10, 15)))
    text = explain_result(
        RuleResult(
            "tide",
            False,
            {"trail_id": "acad-bar-island", "date": "2026-12-03"} | r.values,
        )
    )
    assert "1.5 hours either side of low tide" in text
    assert "Your hike (9 am to 10:15 am) doesn't fit" in text
    assert text.endswith("within one window that day: 10:49 am to 1:49 pm.")


def test_the_real_bar_island_row_is_tidal() -> None:
    from agents.safety.trails import load_trails

    trails = load_trails()
    assert trails["acad-bar-island"].needs_low_tide
    assert trails["acad-bar-island"].tide_window_hours == 1.5
    assert sum(t.needs_low_tide for t in trails.values()) == 1


# ---- data_fresh ------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("fetched_hours_ago", "day", "passed"),
    [
        (6, DAY, True),
        (6.1, DAY, False),
        (1, date(2027, 7, 20), True),  # 7 days ahead
        (1, date(2027, 7, 21), False),  # 8 days ahead
    ],
)
def test_data_fresh(fetched_hours_ago: float, day: date, passed: bool) -> None:
    fetched = CHECKED - timedelta(hours=fetched_hours_ago)
    c = cond(field_provenance={"temp_high_f": Provenance("t", fetched)})
    assert rules.data_fresh(c, day, CHECKED).passed is passed


def test_data_fresh_uses_the_oldest_value() -> None:
    c = cond(
        field_provenance={
            "temp_high_f": Provenance("t", CHECKED - timedelta(hours=1)),
            "sunset": Provenance("t", CHECKED - timedelta(hours=9)),
        }
    )
    assert not rules.data_fresh(c, DAY, CHECKED).passed


# ---- whole plan ------------------------------------------------------------------------
TRAILS = {t.trail_id: t for t in (FLAT, DOME, CLIFF, RUNGS)}


def test_safe_plan_passes_with_no_explanation() -> None:
    check = check_plan([HikeDay(DAY, (hike(),))], {DAY: cond()}, GOOD, TRAILS, CHECKED)
    assert check.status == "pass" and check.flags == [] and explain(check) is None
    # every rule ran once for the day or the hike
    assert len(check.rule_results) == 13


def test_icy_warning_is_shown_but_does_not_flag() -> None:
    icy_flat = replace(FLAT, icy_months=frozenset({12}))
    dec = date(2026, 12, 3)
    result = RuleResult(
        "icy",
        True,
        {"date": dec.isoformat(), "trail_id": "t-flat"}
        | rules.icy(icy_flat, dec, BEGINNER).values,
    )
    check = SafetyCheck("pass", (result,))
    assert check.flags == [] and explain(check) is None
    assert check.warnings == [result]
    text = warnings_text(check) or ""
    assert "traction spikes" in text and "new to hiking" in text
    # a good hiker gets the gear advice without the beginner sentence
    good = RuleResult("icy", True, rules.icy(icy_flat, dec, GOOD).values)
    text = warnings_text(SafetyCheck("pass", (good,))) or ""
    assert "traction spikes" in text and "new to hiking" not in text
    assert warnings_text(SafetyCheck("pass", ())) is None


def test_icy_warning_is_said_once_per_day_with_trail_names() -> None:
    """Sahana's review on #35: a 3-hike icy day gets one note, with names, not three."""
    dec3, dec4 = date(2026, 12, 3), date(2026, 12, 4)
    icy_flat = replace(FLAT, icy_months=frozenset({12}))

    def warned(trail_id: str, day: date) -> RuleResult:
        values = rules.icy(icy_flat, day, BEGINNER).values
        return RuleResult(
            "icy", True, {"date": day.isoformat(), "trail_id": trail_id} | values
        )

    check = SafetyCheck(
        "pass",
        (
            warned("yose-cooks-meadow", dec3),
            warned("yose-lower-yosemite-fall", dec3),
            warned("yose-bridalveil-fall", dec3),
            warned("yose-mirror-lake", dec4),
        ),
    )
    text = warnings_text(check) or ""
    assert text.startswith(
        "On Thu Dec 3, Cook's Meadow Loop, Lower Yosemite Fall Loop and Bridalveil Fall "
        "Trail may all be icy in December. Wear shoes with good grip or traction spikes"
    ), text
    assert (
        "On Fri Dec 4, Mirror Lake (to lake and back) may be icy in December." in text
    )
    assert text.count("traction spikes") == 2  # once per day, not once per hike
    assert text.count("new to hiking") == 2
    assert "yose-" not in text and "month 12" not in text and "2026-12-03" not in text


def test_missing_conditions_flags_never_passes() -> None:
    check = check_plan([HikeDay(DAY, (hike(),))], {}, GOOD, TRAILS, CHECKED)
    assert check.status == "flag" and check.flags == ["data_fresh"]
    assert "no weather data" in (explain(check) or "")


def test_unknown_trail_is_an_error_not_a_pass() -> None:
    with pytest.raises(ValueError, match="unknown trail_id"):
        check_plan(
            [HikeDay(DAY, (hike("t-nope"),))], {DAY: cond()}, GOOD, TRAILS, CHECKED
        )


def test_results_say_which_day_and_hike() -> None:
    check = check_plan(
        [HikeDay(DAY, (hike("t-dome"),))],
        {DAY: cond(precip_chance_pct=60)},
        GOOD,
        TRAILS,
        CHECKED,
    )
    (storm,) = check.failed
    assert storm.values["trail_id"] == "t-dome" and storm.values["date"] == "2027-07-15"


# ---- explanations ----------------------------------------------------------------------
def test_every_rule_has_an_explanation_that_uses_its_numbers() -> None:
    """Make every rule fail once, then check each explanation renders and quotes a number."""
    hot_windy = cond(
        temp_high_f=105,
        precip_chance_pct=60,
        wind_mph=40,
        nws_alerts=(),
        closures=(_closure(trail_id="acad-bar-island", starts_on=DAY),),
        field_provenance={
            "temp_high_f": Provenance("t", CHECKED - timedelta(hours=10))
        },
    )
    bad = replace(
        RUNGS,
        trail_id="acad-bar-island",
        needs_low_tide=True,
        storm_exposure=True,
        max_elevation_ft=9000,
        distance_miles=10,
        elevation_gain_ft=3000,
        closed_months=frozenset({7}),
        icy_months=frozenset({7}),
    )
    check = check_plan(
        [HikeDay(DAY, (hike("acad-bar-island", start=at(5), minutes=900),))],
        {DAY: hot_windy},
        BEGINNER,
        {bad.trail_id: bad},
        CHECKED,
    )
    assert set(check.flags) == {
        "daylight_buffer", "storm_window", "fitness_per_hike", "fitness_per_day",
        "technical_trail", "closure", "season", "icy", "heat", "wind", "altitude",
        "tide", "data_fresh",
    }  # fmt: skip
    for r in check.failed:
        text = explain_result(r)
        assert text and any(ch.isdigit() for ch in text), r.rule_id


# ---- shared format ---------------------------------------------------------------------
def test_contract_fields_match_safety_result() -> None:
    # schemas/ exists on main as an empty folder, so look for the real module.
    contract = pytest.importorskip(
        "schemas.safety_result", reason="schemas/ not on this branch yet (PR #4)"
    )
    check = check_plan(
        [HikeDay(DAY, (hike("t-dome"),))],
        {DAY: cond(precip_chance_pct=60)},
        GOOD,
        TRAILS,
        CHECKED,
    )
    result = contract.SafetyResult(
        **check.contract_fields("trip-1", 2, explain(check), CHECKED)
    )
    assert result.status == "flag" and len(result.rule_results) == 13


# ---- No forecast yet (review on #11) ---------------------------------------------------
NO_FORECAST = {
    "forecast_available": False,
    "temp_high_f": None,
    "temp_low_f": None,
    "precip_chance_pct": None,
    "wind_mph": None,
}


def test_no_forecast_does_not_crash_and_flags_data_fresh() -> None:
    plan = [HikeDay(DAY, (hike("t-rungs"), hike("t-dome", start=at(13))))]
    check = check_plan(plan, {DAY: cond(**NO_FORECAST)}, GOOD, TRAILS, CHECKED)
    assert check.status == "flag" and check.flags == ["data_fresh"]
    assert "no weather forecast" in (explain(check) or "")


def test_no_forecast_values_are_recorded_as_unknown() -> None:
    c = cond(**NO_FORECAST)
    assert rules.heat(hike(), c).values["temp_high_f"] == "unknown"
    assert rules.wind(CLIFF, c).values["wind_mph"] == "unknown"
    assert rules.storm_window(DOME, c).values["precip_chance_pct"] == "unknown"


def test_storm_alerts_still_count_without_a_forecast() -> None:
    c = cond(**NO_FORECAST, nws_alerts=("Winter Storm Warning",))
    assert not rules.storm_window(FLAT, c).passed


def test_planner_can_fix_tells_the_orchestrator_what_to_do() -> None:
    stale = check_plan([HikeDay(DAY, (hike(),))], {}, GOOD, TRAILS, CHECKED)
    assert (
        not stale.planner_can_fix
    )  # missing data: tell the user, don't burn review rounds
    wet = check_plan(
        [HikeDay(DAY, (hike("t-dome"),))],
        {DAY: cond(precip_chance_pct=60)},
        GOOD,
        TRAILS,
        CHECKED,
    )
    assert wet.planner_can_fix  # the Planner can swap the hike


def test_no_forecast_with_the_real_conditions_format() -> None:
    contract = pytest.importorskip(
        "schemas.conditions", reason="schemas/ not on this branch yet (PR #4)"
    )
    prov = {"source": "test", "fetched_at": CHECKED - timedelta(hours=1)}
    real = contract.Conditions(
        park_code="yose",
        date=DAY,
        forecast_available=False,
        sunrise=at(5, 50),
        sunset=at(20, 20),
        daylight_minutes=870,
        field_provenance={
            name: prov
            for name in ("nws_alerts", "sunrise", "sunset", "daylight_minutes")
        },
        provenance=prov,
    )
    check = check_plan(
        [HikeDay(DAY, (hike("t-rungs"),))], {DAY: real}, GOOD, TRAILS, CHECKED
    )
    assert check.flags == ["data_fresh"]


# ---- Readable explanations ---------------------------------------------------------------
def test_explanations_use_trail_names_dates_and_month_names() -> None:
    road = replace(FLAT, closed_months=frozenset({7}))
    check = check_plan(
        [HikeDay(DAY, (hike(),))], {DAY: cond()}, GOOD, {"t-flat": road}, CHECKED
    )
    text = explain(check, names={"t-flat": "Taft Point"}) or ""
    assert (
        "Taft Point on Thu Jul 15 is usually closed, or may be closed, in July." in text
    )
    assert "t-flat" not in text and "month 7" not in text


def test_whole_numbers_drop_the_decimal() -> None:
    easy = replace(FLAT, distance_miles=3.0, elevation_gain_ft=400)
    r = rules.fitness_per_day([easy, easy, easy], DAY, BEGINNER)
    assert "daily limit of 100." in explain_result(r)


# ---- road alerts that name no trail: pass with the alert text (D3, agreed on #57) -------
PARK_LOOP = _closure(
    kind="road",
    name="Park Loop Road",
    status="Park Loop Road   closed for the season except Ocean Drive.",
    trail_id=None,
)


def test_road_alert_with_no_trail_passes_with_a_warning() -> None:
    r = rules.closure(hike("acad-ocean-path"), DAY, cond(closures=(PARK_LOOP,)))
    assert r.passed
    assert r.values == {
        "warning": "road_alert",
        "road": "Park Loop Road",
        "alert_text": "Park Loop Road closed for the season except Ocean Drive.",
    }


def test_road_alert_only_reaches_hikes_on_that_road() -> None:
    other = rules.closure(hike("acad-bar-island"), DAY, cond(closures=(PARK_LOOP,)))
    assert other.passed and "warning" not in other.values
    ended = _closure(**{**PARK_LOOP.__dict__, "ends_on": date(2027, 7, 14)})
    assert (
        "warning"
        not in rules.closure(
            hike("acad-ocean-path"), DAY, cond(closures=(ended,))
        ).values
    )


def test_a_trail_closure_still_blocks_even_with_a_road_alert() -> None:
    closed = _closure(trail_id="acad-ocean-path", name="Ocean Path")
    r = rules.closure(hike("acad-ocean-path"), DAY, cond(closures=(PARK_LOOP, closed)))
    assert not r.passed


def test_long_alert_text_is_cut_short() -> None:
    long = _closure(**{**PARK_LOOP.__dict__, "status": "Closed. " * 100})
    r = rules.closure(hike("acad-ocean-path"), DAY, cond(closures=(long,)))
    assert len(str(r.values["alert_text"])) == rules.ALERT_TEXT_MAX


def test_road_alert_note_names_every_hike_once() -> None:
    from agents.safety.trails import load_trails

    trails = load_trails()
    day = HikeDay(
        DAY,
        (
            hike("acad-ocean-path", start=at(8)),
            hike("acad-gorham-mountain", start=at(11)),
        ),
    )
    check = check_plan([day], {DAY: cond(closures=(PARK_LOOP,))}, GOOD, trails, CHECKED)
    names = {t: trails[t].name for t in ("acad-ocean-path", "acad-gorham-mountain")}
    text = warnings_text(check, names)
    assert text is not None and text.count("Park Loop Road, the road to") == 1
    assert names["acad-ocean-path"] in text and names["acad-gorham-mountain"] in text
    assert '"Park Loop Road closed for the season except Ocean Drive."' in text
    assert "check that you can drive to the trailhead" in text


def test_works_with_hussains_real_alert_matching() -> None:
    """An NPS alert about Park Loop Road, matched by tools.closures, reaches Safety."""
    from tools.closures import Alerts, alert_closures

    alert = {
        "title": "Park Loop Road closed for winter",
        "description": "Ocean Drive open.",
    }
    found = alert_closures("acad", Alerts((alert,), CHECKED))
    assert [(c.kind, c.name, c.trail_id) for c in found] == [
        ("road", "Park Loop Road", None)
    ]
    r = rules.closure(hike("acad-bubbles"), DAY, cond(closures=tuple(found)))
    assert r.passed and r.values["warning"] == "road_alert"
    assert r.values["alert_text"] == "Park Loop Road closed for winter"


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        (
            "Road closed. Call (207) 288-3338 or 207.288.3338 for updates.",
            "Road closed. Call [number removed] or [number removed] for updates.",
        ),
        (
            "Details at https://www.nps.gov/acad/x.htm and nps.gov/acad.",
            "Details at [link removed] and [link removed]",
        ),
        ("Email help@example.com today.", "Email [link removed] today."),
        (
            "Closed Dec 1, 2026 to April 14, 2027 except Ocean Drive.",
            "Closed Dec 1, 2026 to April 14, 2027 except Ocean Drive.",
        ),
    ],
)
def test_quoted_alert_drops_links_and_phone_numbers(text: str, shown: str) -> None:
    """Vidhu's #71 note: an alert must not hand the hiker a link or a number to call."""
    assert rules.quoted_alert(text) == shown
