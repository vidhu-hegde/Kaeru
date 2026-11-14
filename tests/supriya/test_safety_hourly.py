"""Storm, heat and wind rules with hourly weather (schema 2.1.0, RULES.md request D2).

With hourly data, only the hours the hiker is out count: a morning hike on a day with
afternoon storms passes. Without full hourly cover, the rules use the whole-day values.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

import pytest

from agents.safety import rules
from agents.safety.checker import check_plan
from agents.safety.explain import explain
from agents.safety.plan import Conditions, Hike, HikeDay, HourlyWeather, Provenance
from agents.safety.rules import Profile
from agents.safety.trails import Trail

TZ = timezone(timedelta(hours=-7))
DAY = date(2027, 7, 15)
CHECKED = datetime(2027, 7, 13, 8, tzinfo=TZ)
GOOD = Profile("good", "monthly", 8, 800)

FLAT = Trail("t-flat", "Flat walk", "yose", 2.0, 100, 4000, False, False, False)
DOME = replace(FLAT, trail_id="t-dome", storm_exposure=True)
CLIFF = replace(FLAT, trail_id="t-cliff", cliff_exposure=True)


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 7, 15, hour, minute, tzinfo=TZ)


def hours(**by_hour: dict[str, float]) -> tuple[HourlyWeather, ...]:
    """A full day of calm, mild hours; `h14={"thunder_chance_pct": 50}` changes 2 pm."""
    out = []
    for h in range(24):
        v: dict[str, float] = {
            "temp_f": 70,
            "precip_chance_pct": 5,
            "thunder_chance_pct": 0,
            "wind_mph": 5,
        }
        v |= by_hour.get(f"h{h}", {})
        out.append(
            HourlyWeather(
                at(h),
                v["temp_f"],
                int(v["precip_chance_pct"]),
                int(v["thunder_chance_pct"]),
                v["wind_mph"],
            )
        )
    return tuple(out)


def afternoon(**values: float) -> dict[str, dict[str, float]]:
    """The same values from 1 pm to 6 pm."""
    return {f"h{h}": dict(values) for h in range(13, 19)}


def cond(hourly: tuple[HourlyWeather, ...] = (), **kw: object) -> Conditions:
    base: dict[str, object] = {
        "park_code": "yose",
        "date": DAY,
        "temp_high_f": 78,
        "temp_low_f": 52,
        "precip_chance_pct": 10,
        "wind_mph": 8,
        "sunrise": at(5, 50),
        "sunset": at(20, 20),
        "field_provenance": {"temp_high_f": Provenance("t", CHECKED)},
        "hourly": hourly,
    }
    base.update(kw)
    return Conditions(**base)  # type: ignore[arg-type]


def hike(start: datetime, minutes: int, trail_id: str = "t-flat") -> Hike:
    return Hike(trail_id, start, start + timedelta(minutes=minutes), minutes)


MORNING = hike(at(7), 180)  # 7:00 to 10:00
AFTERNOON = hike(at(14), 180)  # 2:00 to 5:00 pm


# ---- which hours count -----------------------------------------------------------------
def test_hike_hours_are_the_hours_the_hiker_is_out() -> None:
    c = cond(hours())
    assert [h.time.hour for h in rules.hike_hours(MORNING, c)] == [7, 8, 9]
    half_past = hike(at(9, 30), 90)  # 9:30 to 11:00
    assert [h.time.hour for h in rules.hike_hours(half_past, c)] == [9, 10]


def test_missing_or_partial_hourly_means_whole_day_values() -> None:
    assert rules.hike_hours(MORNING, cond()) == []  # no hourly data
    from_8am = tuple(h for h in hours() if h.time.hour >= 8)
    assert rules.hike_hours(MORNING, cond(from_8am)) == []  # 7 am hour missing
    gap = tuple(h for h in hours() if h.time.hour != 8)
    assert rules.hike_hours(MORNING, cond(gap)) == []  # hole in the middle


# ---- storm -----------------------------------------------------------------------------
def test_morning_hike_passes_before_afternoon_thunderstorms() -> None:
    """The example from the team: cool and calm 7-10 am, storms at 2 pm."""
    c = cond(
        hours(**afternoon(thunder_chance_pct=50, precip_chance_pct=60)),
        precip_chance_pct=60,
    )
    morning = rules.storm_window(DOME, c, MORNING)
    assert morning.passed
    assert morning.values["weather_source"] == "hourly"
    assert morning.values["thunder_chance_pct"] == 0
    afternoon_hike = rules.storm_window(DOME, c, AFTERNOON)
    assert not afternoon_hike.passed
    assert afternoon_hike.values["thunder_chance_pct"] == 50


@pytest.mark.parametrize(("thunder", "passed"), [(29, True), (30, False)])
def test_thunder_in_any_hike_hour_flags_any_trail(thunder: int, passed: bool) -> None:
    c = cond(
        hours(h9={"thunder_chance_pct": thunder})
    )  # only the last hour of the hike
    assert rules.storm_window(FLAT, c, MORNING).passed is passed


def test_rain_on_exposed_trail_uses_the_hike_hours() -> None:
    wet_afternoon = cond(hours(**afternoon(precip_chance_pct=70)), precip_chance_pct=70)
    assert rules.storm_window(DOME, wet_afternoon, MORNING).passed
    assert not rules.storm_window(DOME, wet_afternoon, AFTERNOON).passed
    # without hourly data the whole-day 70% still flags the morning hike (safe side)
    assert not rules.storm_window(DOME, cond(precip_chance_pct=70), MORNING).passed


def test_storm_alert_still_flags_the_whole_day() -> None:
    c = cond(hours(), nws_alerts=("Severe Thunderstorm Watch for Mariposa County",))
    assert not rules.storm_window(FLAT, c, MORNING).passed


# ---- heat ------------------------------------------------------------------------------
def test_early_hike_on_a_hot_day_passes() -> None:
    hot_afternoon = afternoon(temp_f=96)
    c = cond(hours(**hot_afternoon), temp_high_f=96)
    early = rules.heat(MORNING, c)  # 3 h hike, 70 F while out
    assert early.passed
    assert early.values["temp_high_f"] == 70
    assert not rules.heat(AFTERNOON, c).passed  # 3 h at 96 F
    # without hourly data the day's high flags the morning hike too (safe side)
    assert not rules.heat(MORNING, cond(temp_high_f=96)).passed


def test_very_hot_hour_flags_even_a_short_hike() -> None:
    c = cond(hours(h14={"temp_f": 104}))
    assert not rules.heat(hike(at(14), 30), c).passed
    assert rules.heat(hike(at(10), 30), c).passed


# ---- wind ------------------------------------------------------------------------------
def test_wind_uses_the_hike_hours() -> None:
    windy_afternoon = cond(hours(**afternoon(wind_mph=35)), wind_mph=35)
    assert rules.wind(CLIFF, windy_afternoon, MORNING).passed
    assert not rules.wind(CLIFF, windy_afternoon, AFTERNOON).passed
    assert not rules.wind(CLIFF, cond(wind_mph=35), MORNING).passed


# ---- whole plan and explanations -------------------------------------------------------
def test_whole_plan_and_plain_words() -> None:
    c = cond(hours(**afternoon(thunder_chance_pct=60, temp_f=95)), temp_high_f=95)
    trails = {t.trail_id: t for t in (FLAT,)}
    ok = check_plan([HikeDay(DAY, (MORNING,))], {DAY: c}, GOOD, trails, CHECKED)
    assert ok.status == "pass", ok.flags
    late = check_plan([HikeDay(DAY, (AFTERNOON,))], {DAY: c}, GOOD, trails, CHECKED)
    assert late.flags == ["heat", "storm_window"]
    text = explain(late) or ""
    assert (
        "Thunderstorms are possible" in text and "60% chance while you're out" in text
    )
    assert "It gets up to 95 F during" in text and "earlier start" in text


def test_works_with_the_shared_conditions_format() -> None:
    schemas = pytest.importorskip("schemas.conditions")
    prov = {"source": "nws", "fetched_at": CHECKED}
    real = schemas.Conditions(
        park_code="yose",
        date=DAY,
        forecast_available=True,
        temp_high_f=95,
        temp_low_f=60,
        precip_chance_pct=60,
        wind_mph=10,
        nws_alerts=(),
        sunrise=at(5, 50),
        sunset=at(20, 20),
        daylight_minutes=870,
        closures=(),
        provenance=prov,
        field_provenance=dict.fromkeys(
            (
                "temp_high_f",
                "temp_low_f",
                "precip_chance_pct",
                "wind_mph",
                "nws_alerts",
                "sunrise",
                "sunset",
                "daylight_minutes",
                "hourly",
            ),
            prov,
        ),
        hourly=[
            {
                "time": h.time,
                "temp_f": h.temp_f,
                "precip_chance_pct": h.precip_chance_pct,
                "thunder_chance_pct": h.thunder_chance_pct,
                "wind_mph": h.wind_mph,
            }
            for h in hours(**afternoon(thunder_chance_pct=60))
        ],
    )
    assert rules.storm_window(DOME, real, MORNING).passed
    assert not rules.storm_window(DOME, real, AFTERNOON).passed
