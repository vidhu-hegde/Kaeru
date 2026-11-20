"""The Trip Planner and the Conditions agent (#57): closures and start times.

- A trail closed that day in `Conditions.closures` is left out before choosing (with Safety's
  own closure rule), instead of waiting for Safety to flag it.
- With an hourly forecast, start times are ranked by Hussain's weather comfort score
  (`weather_window_score` scoring): the same hikes start later when that is clearly more
  comfortable and they are all still back before dark. The trails never change, and Safety
  still decides what is safe.

All weather here is made up in the test (no web call).
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from agents.planner import TripPlanner
from agents.planner.planner import (
    SCORE_MARGIN,
    _clearly_better,
    _comfort,
    _hourly_forecast,
    _single_trail_ok,
    safety_profile,
)
from agents.safety.checker import check_plan
from agents.safety.trails import load_trails
from orchestrator import fakes
from orchestrator.agents import PlannerRequest
from schemas.conditions import Closure, Conditions, HourlyWeather

TRAILS = load_trails()
PT = fakes.PARK_TZ["yose"]
DAYS = [date(2026, 12, 3) + timedelta(days=i) for i in range(3)]  # the demo trip
DEC4 = DAYS[1]


def profile(fitness="moderate", experience="monthly", miles=5, climb=1000):
    return fakes.make_profile(fitness=fitness, experience=experience).model_copy(
        update={"recent_longest_miles": miles, "recent_climb_ft": climb}
    )


def conditions(days):
    return tuple(fakes.make_conditions(d, park="yose") for d in days)


def request(prof, conds):
    res = fakes.make_reservation(arrival=DAYS[0], departure=DAYS[-1]).model_copy(
        update={"campground_id": 232447}  # Upper Pines
    )
    return PlannerRequest(
        trip_id="t-1",
        revision=1,
        reservation=res,
        profile=prof,
        conditions=conds,
        feedback=(),
    )


def planner():
    return TripPlanner(clock=lambda: fakes.NOW)


def safety(plan, req):
    return check_plan(
        plan.days,
        {c.date: c for c in req.conditions},
        safety_profile(req.profile),
        TRAILS,
        fakes.NOW,
    )


def with_hourly(
    cond: Conditions,
    rain: dict[int, int] | None = None,
    temp_f: float = 55.0,
    sunset_hour: int | None = None,
) -> Conditions:
    """The same day with an hourly forecast: dry and mild unless `rain` (hour -> %) says
    otherwise. `sunset_hour` gives a longer day, so a later start can still fit every hike."""
    rain = rain or {}
    d = cond.date
    hourly = tuple(
        HourlyWeather(
            time=datetime.combine(d, time(h), PT),
            temp_f=temp_f,
            precip_chance_pct=rain.get(h, 0),
            thunder_chance_pct=0,
            wind_mph=3.0,
        )
        for h in range(24)
    )
    data = cond.model_dump()
    data["hourly"] = hourly
    data["field_provenance"] = {
        **cond.field_provenance,
        "hourly": fakes.prov("fake nws hourly", fakes.NOW),
    }
    if sunset_hour is not None:
        sunset = datetime.combine(d, time(sunset_hour), PT)
        data["sunset"] = sunset
        data["daylight_minutes"] = int((sunset - cond.sunrise).total_seconds() // 60)
    return Conditions(**data)


def closed(cond: Conditions, trail_id: str | None, **kw) -> Conditions:
    cl = Closure(
        kind="trail" if trail_id else "road",
        name=kw.pop("name", "Test closure"),
        status="Closed for repairs",
        trail_id=trail_id,
        provenance=fakes.prov("fake nps alerts", fakes.NOW),
        **kw,
    )
    return cond.model_copy(update={"closures": (*cond.closures, cl)})


def plan_with(conds, prof=None):
    req = request(prof or profile(), conds=tuple(conds))
    return req, planner().plan(req)


def day_of(plan, d):
    return next(x for x in plan.days if x.date == d)


def trail_ids(day):
    return [h.trail_id for h in day.hikes]


# ---- closures --------------------------------------------------------------------------------
def test_a_trail_closed_that_day_is_never_chosen():
    usual = day_of(plan_with(conditions(DAYS))[1], DEC4)
    gone = usual.hikes[0].trail_id  # a trail the Planner picks on Dec 4 when it's open
    conds = [closed(c, gone) if c.date == DEC4 else c for c in conditions(DAYS)]
    req, plan = plan_with(conds)
    assert gone not in trail_ids(day_of(plan, DEC4))
    assert safety(plan, req).status == "pass"


def test_the_closure_is_left_out_before_choosing_not_caught_by_safety_afterwards():
    cond = conditions([DEC4])[0]
    trail = TRAILS["yose-mirror-lake"]
    prof = safety_profile(profile())
    assert _single_trail_ok(trail, DEC4, cond, prof)
    assert not _single_trail_ok(trail, DEC4, closed(cond, trail.trail_id), prof)


def test_a_closure_with_dates_only_counts_on_those_dates():
    cond = conditions([DEC4])[0]
    trail = TRAILS["yose-mirror-lake"]
    prof = safety_profile(profile())
    later = closed(cond, trail.trail_id, starts_on=date(2026, 12, 10))
    over = closed(cond, trail.trail_id, ends_on=date(2026, 12, 1))
    today = closed(
        cond, trail.trail_id, starts_on=date(2026, 12, 4), ends_on=date(2026, 12, 4)
    )
    assert _single_trail_ok(trail, DEC4, later, prof)
    assert _single_trail_ok(trail, DEC4, over, prof)
    assert not _single_trail_ok(trail, DEC4, today, prof)


def test_a_road_alert_with_no_trail_still_lets_the_trail_be_planned():
    """Safety passes these with a warning (the alert text is shown next to the hike), so the
    Planner keeps them too."""
    cond = closed(conditions([DEC4])[0], None, name="Mariposa Grove Road")
    trail = TRAILS["yose-grizzly-giant"]
    assert _single_trail_ok(trail, DEC4, cond, safety_profile(profile()))


# ---- start times by weather comfort ----------------------------------------------------------
def test_a_rainy_morning_moves_the_start_later_when_every_hike_still_fits():
    rain = {8: 35, 9: 35}  # below Safety's storm limit (40%), but uncomfortable
    long_day = [with_hourly(c, sunset_hour=19) for c in conditions(DAYS)]
    _, dry = plan_with(long_day)
    wet_days = [
        with_hourly(c, rain=rain, sunset_hour=19) if c.date == DEC4 else c
        for c in long_day
    ]
    req, wet = plan_with(wet_days)
    first = day_of(wet, DEC4).hikes[0]
    assert first.start_time >= datetime.combine(DEC4, time(10), PT)
    # Only the time moves: the same trails, in the same order.
    assert trail_ids(day_of(wet, DEC4)) == trail_ids(day_of(dry, DEC4))
    assert day_of(dry, DEC4).hikes[0].start_time < datetime.combine(DEC4, time(10), PT)
    assert safety(wet, req).status == "pass"


def test_even_weather_keeps_the_usual_start():
    _, without = plan_with(conditions(DAYS))
    _, flat = plan_with([with_hourly(c) for c in conditions(DAYS)])
    assert [[(h.trail_id, h.start_time) for h in d.hikes] for d in flat.days] == [
        [(h.trail_id, h.start_time) for h in d.hikes] for d in without.days
    ]


def test_better_weather_never_costs_a_hike():
    """Dec 5 (usual December daylight): Vernal Fall footbridge from 8:01, then half the Valley
    Loop back at 15:05. Starting 1 or 2 hours later, the loop would end after 15:55 (sunset
    minus Safety's hour), so the rainy-morning start is kept, hikes and times unchanged."""
    _, without = plan_with(conditions(DAYS))
    rainy = [
        with_hourly(c, rain={8: 35, 9: 35}) if c.date == DAYS[2] else c
        for c in conditions(DAYS)
    ]
    req, plan = plan_with(rainy)
    times = [(h.trail_id, h.start_time) for h in day_of(plan, DAYS[2]).hikes]
    assert times == [(h.trail_id, h.start_time) for h in day_of(without, DAYS[2]).hikes]
    assert len(times) == 2
    assert safety(plan, req).status == "pass"


def test_only_a_clear_comfort_margin_moves_the_start():
    assert not _clearly_better(50 + SCORE_MARGIN - 1, 50)  # too small to move the plan
    assert _clearly_better(50 + SCORE_MARGIN, 50)
    assert not _clearly_better(None, 50) and not _clearly_better(90, None)


def test_no_hourly_forecast_means_no_ranking():
    cond = conditions([DEC4])[0]  # fake weather: no hourly
    assert _hourly_forecast(cond) is None
    assert _hourly_forecast(None) is None
    far = cond.model_copy(update={"forecast_available": False})
    assert _hourly_forecast(far) is None


def test_the_comfort_score_is_the_days_least_comfortable_hike():
    _, plan = plan_with([with_hourly(c) for c in conditions(DAYS)])
    day = day_of(plan, DEC4)
    dry = with_hourly(conditions([DEC4])[0])
    assert _comfort(day.hikes, _hourly_forecast(dry), "yose", DEC4) == 100
    start = day.hikes[0].start_time.hour
    wet = with_hourly(conditions([DEC4])[0], rain={start: 30})
    assert _comfort(day.hikes, _hourly_forecast(wet), "yose", DEC4) == 100 - 12
    assert _comfort((), _hourly_forecast(dry), "yose", DEC4) is None
