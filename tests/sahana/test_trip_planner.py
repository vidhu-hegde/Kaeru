"""Tests for the Trip Planner (agents/planner/).

The task: 2 to 3 hikes per day that fit the user's fitness, with start times and a gear list,
on the MCP tools. Every plan is checked with Supriya's real Safety Checker, so "fits" means
exactly what Safety means.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest

from agents.planner import TEN_ESSENTIALS, NoSafeHikes, TripPlanner, pace_factor
from agents.planner.planner import ARRIVAL_START, DAYLIGHT_BUFFER, safety_profile
from agents.safety.checker import check_plan
from agents.safety.rules import DAYLIGHT_BUFFER_MIN, NOT_FIXABLE, hike_step
from agents.safety.trails import difficulty_score, load_trails
from orchestrator import Orchestrator, fakes, make_stub_agents
from orchestrator.adapters import ReviewerAdapter
from orchestrator.agents import PlannerRequest
from orchestrator.status import TripStatus
from tools import call_tool

TRAILS = load_trails()
LADDER = (50.0, 100.0, 150.0, 200.0, float("inf"))
DEMO = (date(2026, 12, 3), date(2026, 12, 5))  # Upper Pines, the demo trip


def profile(fitness="moderate", experience="monthly", miles=5, climb=1000):
    return fakes.make_profile(fitness=fitness, experience=experience).model_copy(
        update={"recent_longest_miles": miles, "recent_climb_ft": climb}
    )


def conditions(days, park="yose", storm=False):
    return tuple(fakes.make_conditions(d, park=park, storm=storm) for d in days)


def request(
    prof,
    arrival=DEMO[0],
    departure=DEMO[1],
    campground=232447,
    park="yose",
    conds=None,
    feedback=(),
):
    res = fakes.make_reservation(arrival=arrival, departure=departure).model_copy(
        update={"campground_id": campground}
    )
    days = [arrival + timedelta(days=i) for i in range((departure - arrival).days + 1)]
    return PlannerRequest(
        trip_id="t-1",
        revision=1,
        reservation=res,
        profile=prof,
        conditions=conds if conds is not None else conditions(days, park),
        feedback=tuple(feedback),
    )


def planner(clock=fakes.NOW):
    return TripPlanner(clock=lambda: clock)


def hikes(plan):
    return [h for d in plan.days for h in d.hikes]


def safety(plan, req):
    return check_plan(
        plan.days,
        {c.date: c for c in req.conditions},
        safety_profile(req.profile),
        TRAILS,
        fakes.NOW,
    )


LEVELS = [
    ("beginner", "rarely", None, None),  # no recent hike: the strictest band (50)
    ("beginner", "few_per_year", 2, 300),
    ("moderate", "monthly", 5, 1000),
    ("good", "weekly", 8, 2000),
    ("very_good", "weekly", 12, 2000),
]


# ---- the plan passes Safety and fits the hiker ---------------------------------------------
@pytest.mark.parametrize("fitness, experience, miles, climb", LEVELS)
def test_the_demo_trip_passes_every_safety_rule(fitness, experience, miles, climb):
    req = request(profile(fitness, experience, miles, climb))
    plan = planner().plan(req)
    check = safety(plan, req)
    assert check.status == "pass", check.flags
    assert plan.trip_id == "t-1" and plan.revision == 1
    assert plan.days, "at least one day with a hike"


@pytest.mark.parametrize("fitness, experience, miles, climb", LEVELS)
def test_every_hike_fits_the_hikers_fitness_band(fitness, experience, miles, climb):
    """The Planner test's measure (proposal: at least 90% of hikes in the band). Since the
    Planner filters with Safety's own band, it should be 100%."""
    prof = profile(fitness, experience, miles, climb)
    band = LADDER[hike_step(safety_profile(prof))]
    plan = planner().plan(request(prof))
    for h in hikes(plan):
        miles_, gain = TRAILS[h.trail_id].miles_and_gain(h.start_time.month)
        assert difficulty_score(miles_, gain) <= band, h.trail_id


def test_a_true_beginner_gets_easy_hikes_on_the_demo_day():
    """Dec 3 used to give a beginner nothing (#30, fixed by #35). Now: easy valley walks."""
    prof = profile("beginner", "rarely", None, None)
    plan = planner().plan(request(prof))
    assert len(hikes(plan)) >= 3
    for h in hikes(plan):
        miles_, gain = TRAILS[h.trail_id].miles_and_gain(12)
        assert difficulty_score(miles_, gain) <= 50


@pytest.mark.parametrize("fitness, experience, miles, climb", LEVELS[2:])
def test_two_to_three_hikes_every_day_including_the_arrival_afternoon(
    fitness, experience, miles, climb
):
    """The task: 2 to 3 hikes per day. The arrival afternoon (after the 12:30 check-in) used
    to get one long hike; now it tries shorter trails first when that fits more."""
    plan = planner().plan(request(profile(fitness, experience, miles, climb)))
    assert [d.date for d in plan.days] == [date(2026, 12, d) for d in (3, 4, 5)]
    assert all(2 <= len(d.hikes) <= 3 for d in plan.days), [
        len(d.hikes) for d in plan.days
    ]


def test_when_there_arent_enough_trails_they_are_shared_out_across_the_days():
    """A beginner in December has only 4 safe trails for a 3-day trip (the Happy Isles walk
    makes Vernal Fall too long, #42), and no trail is planned twice. They get 2 + 1 + 1,
    not 2 + 2 and an empty last day."""
    plan = planner().plan(request(profile("beginner", "rarely", None, None)))
    assert [len(d.hikes) for d in plan.days] == [2, 1, 1]


def test_a_one_night_trip_gets_two_to_three_hikes_both_days():
    plan = planner().plan(
        request(
            profile("moderate"), arrival=date(2026, 12, 3), departure=date(2026, 12, 4)
        )
    )
    assert all(2 <= len(d.hikes) <= 3 for d in plan.days)


def test_daylight_still_wins_over_the_two_hike_target():
    """If two hikes can't be back an hour before sunset, the day gets fewer, never a late one."""
    days = [DEMO[0] + timedelta(days=i) for i in range(3)]
    early = tuple(
        c.model_copy(update={"sunset": c.sunset.replace(hour=14, minute=0)})
        for c in conditions(days)
    )
    req = request(profile("moderate"), conds=early)
    plan = planner().plan(req)
    # No hike fits the arrival afternoon at all, so that day may be missing from the plan.
    arrival = next((d for d in plan.days if d.date == DEMO[0]), None)
    for d in plan.days:
        for h in d.hikes:
            assert h.expected_return <= h.expected_return.replace(hour=13, minute=0)
    # 12:30 start and back by 13:00: no room for two hikes.
    assert arrival is None or len(arrival.hikes) < 2


@pytest.mark.parametrize("fitness, experience, miles, climb", LEVELS)
def test_no_trail_is_ever_planned_twice_in_a_trip(fitness, experience, miles, climb):
    """The Reviewer sends a repeated trail back (`repeated_trail`), so the Planner never
    repeats one, even when that means fewer hikes."""
    plan = planner().plan(request(profile(fitness, experience, miles, climb)))
    ids = [h.trail_id for h in hikes(plan)]
    assert len(ids) == len(set(ids))


def test_overlapping_trails_are_never_on_the_same_day():
    req = request(
        profile("very_good", "weekly", 12, 2000),
        arrival=date(2027, 6, 10),
        departure=date(2027, 6, 13),
    )
    for day in planner().plan(req).days:
        ids = {h.trail_id for h in day.hikes}
        mist = {"yose-mist-vernal", "yose-mist-nevada", "yose-vernal-footbridge"}
        assert len(ids & mist) <= 1, day.date
        assert not {"yose-columbia-rock", "yose-upper-yosemite-fall"} <= ids, day.date


# ---- times ---------------------------------------------------------------------------------
def test_start_times_and_daylight():
    req = request(profile("good", "weekly", 8, 2000))
    by_day = {c.date: c for c in req.conditions}
    for day in planner().plan(req).days:
        c = by_day[day.date]
        first = day.hikes[0]
        assert first.start_time >= c.sunrise
        if day.date == DEMO[0]:
            assert first.start_time.time() >= ARRIVAL_START  # after check-in
        for h in day.hikes:
            assert h.expected_return <= c.sunset - DAYLIGHT_BUFFER
        for a, b in zip(day.hikes, day.hikes[1:]):
            assert b.start_time > a.expected_return  # drive + gap between hikes


def test_every_number_comes_from_the_tools():
    plan = planner().plan(request(profile("moderate")))
    for h in hikes(plan):
        assert h.provenance.source.startswith("mcp:")


def test_pace_follows_fitness():
    assert pace_factor(profile("good")) == 1.0
    assert pace_factor(profile("beginner")) > pace_factor(profile("moderate")) > 1.0
    assert pace_factor(profile("moderate", "rarely")) > pace_factor(profile("moderate"))
    assert pace_factor(profile("very_good")) < 1.0


# ---- fixing and stopping -------------------------------------------------------------------
def test_technical_trails_only_for_fit_regular_hikers_in_dry_weather():
    june = (date(2027, 6, 15), date(2027, 6, 17))
    kw = {
        "arrival": june[0],
        "departure": june[1],
        "campground": 232508,
        "park": "acad",
    }
    moderate = planner().plan(request(profile("moderate"), **kw))
    assert "acad-beehive" not in {h.trail_id for h in hikes(moderate)}
    assert "acad-precipice" not in {h.trail_id for h in hikes(moderate)}


def test_a_trail_named_in_feedback_is_not_used_again():
    first = planner().plan(request(profile("moderate")))
    named = hikes(first)[0]
    again = planner().plan(
        request(profile("moderate"), feedback=[f"Too long: {named.name}"])
    )
    assert named.trail_id not in {h.trail_id for h in hikes(again)}


def test_a_storm_warning_every_day_means_no_safe_hikes():
    days = [DEMO[0] + timedelta(days=i) for i in range(3)]
    req = request(profile("moderate"), conds=conditions(days, storm=True))
    with pytest.raises(NoSafeHikes, match="couldn't"):
        planner().plan(req)


def test_no_safe_hikes_is_the_orchestrators_own_error_by_type():
    """#103: the Planner's NoSafeHikes subclasses the port's, so the Orchestrator recognises
    it by type, not only by its name. It is still a ValueError, as before."""
    from orchestrator.agents import NoSafeHikes as PortNoSafeHikes
    from orchestrator.agents import is_no_safe_hikes

    days = [DEMO[0] + timedelta(days=i) for i in range(3)]
    req = request(profile("moderate"), conds=conditions(days, storm=True))
    with pytest.raises(PortNoSafeHikes) as raised:
        planner().plan(req)
    assert isinstance(raised.value, ValueError)
    assert is_no_safe_hikes(raised.value)
    assert issubclass(NoSafeHikes, PortNoSafeHikes)


def test_no_forecast_yet_is_left_for_the_orchestrator():
    """A trip weeks away fails Safety's data_fresh rule, which no hike choice can fix. The
    Planner still returns its plan instead of looping or giving up (Supriya, #20)."""
    early = datetime(2026, 11, 1, 15, 0, tzinfo=fakes.NOW.tzinfo)
    req = request(profile("moderate"))
    plan = planner(clock=early).plan(req)
    check = check_plan(
        plan.days,
        {c.date: c for c in req.conditions},
        safety_profile(req.profile),
        TRAILS,
        early,
    )
    assert check.flags and set(check.flags) <= NOT_FIXABLE


# ---- gear ----------------------------------------------------------------------------------
def test_every_day_of_the_plan_carries_its_gear_list():
    """Schema 2.2.0 (#49): the gear list travels with the plan in `HikeDay.gear`."""
    plan = planner().plan(request(profile("moderate")))
    for day in plan.days:
        assert day.gear[: len(TEN_ESSENTIALS)] == TEN_ESSENTIALS
    dec = plan.days[0].gear
    assert any("traction" in g for g in dec)  # icy December trails
    assert any("Warm hat" in g for g in dec)  # the fake forecast's low is 30°F


def test_gear_without_a_forecast_says_so():
    from agents.planner import gear_for_day

    class NoForecast:
        forecast_available = False
        temp_high_f = temp_low_f = precip_chance_pct = None

    items = gear_for_day(date(2027, 6, 1), [], NoForecast(), TRAILS)
    assert any("no detailed forecast" in g for g in items)


# ---- review follow-ups (#48) ---------------------------------------------------------------
def test_the_daylight_buffer_is_safetys_own_number():
    """Supriya: read Safety's buffer so the two never drift apart."""
    assert DAYLIGHT_BUFFER == timedelta(minutes=DAYLIGHT_BUFFER_MIN)


def not_recommended(trail_ids):
    """call_tool, except `list_trails` says these trails are outside their NPS season."""

    def call(name, args):
        out = call_tool(name, args)
        if name == "list_trails":
            out = [
                {**t, "recommended_on_date": False} if t["trail_id"] in trail_ids else t
                for t in out
            ]
        return out

    return call


def test_trails_outside_their_recommended_season_go_last():
    """Hussain: a trail NPS doesn't recommend that month is only used when nothing
    recommended fits."""
    req = request(profile("moderate"))
    first = planner().plan(req).days[0].hikes[0].trail_id
    p = TripPlanner(call=not_recommended({first}), clock=lambda: fakes.NOW)
    plan = p.plan(req)
    assert first not in {h.trail_id for h in plan.days[0].hikes}
    assert safety(plan, req).status == "pass"


def test_an_off_season_trail_never_fills_a_third_place():
    """Out-of-season trails only help a day reach 2 hikes."""
    req = request(profile("very_good", "weekly", 12, 2000))
    p = TripPlanner(call=not_recommended(set(TRAILS)), clock=lambda: fakes.NOW)
    assert all(len(d.hikes) <= 2 for d in p.plan(req).days)


def test_trails_outside_their_season_are_ranked_last_not_skipped():
    """If every trail is outside its recommended season, the hiker still gets hikes on
    the same days, up to 2 a day."""
    req = request(profile("moderate"))
    usual = planner().plan(req)
    p = TripPlanner(call=not_recommended(set(TRAILS)), clock=lambda: fakes.NOW)
    plan = p.plan(req)
    assert [d.date for d in plan.days] == [d.date for d in usual.days]
    assert all(
        min(2, len(u.hikes)) == len(d.hikes) for u, d in zip(usual.days, plan.days)
    )


def test_acadia_in_december_starts_with_trails_nps_recommends():
    """Real data: Beehive, the Bubbles and Gorham are open in December but not
    recommended, so the first days use recommended trails."""
    days = [DEMO[0] + timedelta(days=i) for i in range(3)]
    req = request(
        profile("moderate"),
        campground=234674,
        park="acad",
        conds=conditions(days, "acad"),
    )
    plan = planner().plan(req)
    for day in plan.days[:2]:
        listed = call_tool(
            "list_trails", {"park_code": "acad", "date": day.date.isoformat()}
        )
        off = {t["trail_id"] for t in listed if t["recommended_on_date"] is False}
        assert not off & {h.trail_id for h in day.hikes}, day.date


# ---- the orchestrator ----------------------------------------------------------------------
def test_the_planner_plugs_into_the_orchestrator_with_the_real_reviewer():
    agents = make_stub_agents(planner=planner(), reviewer=ReviewerAdapter())
    orch = Orchestrator(agents, clock=lambda: fakes.NOW)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hello")
    orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    trip = orch.confirm("t-1", list(fakes.ALL_FIELDS))
    assert trip.status == TripStatus.PLAN_READY, trip.escalation
    assert trip.plan.revision == 1  # approved on the first try: nothing sent back
