"""Reviewer tests: one good plan that passes, then one broken thing at a time."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from agents.reviewer import MAX_ROUNDS, TrailFacts, load_trail_facts, review
from agents.reviewer.reviewer import TRAILS_CSV

PDT = timezone(timedelta(hours=-7))


@dataclass(frozen=True)
class Prov:
    source: str = "mcp:math_tools"


@dataclass(frozen=True)
class Hike:
    trail_id: str
    name: str
    distance_miles: float
    elevation_gain_ft: float
    est_duration_minutes: int
    start_time: datetime
    expected_return: datetime
    provenance: Prov = Prov()


@dataclass(frozen=True)
class Day:
    date: date
    hikes: tuple[Hike, ...]


@dataclass(frozen=True)
class Plan:
    trip_id: str
    days: tuple[Day, ...]
    revision: int = 1


@dataclass(frozen=True)
class Booking:
    campground_id: int = 232447  # Upper Pines, Yosemite
    arrival_date: date = date(2027, 7, 14)
    departure_date: date = date(2027, 7, 16)  # one full day: Jul 15
    is_fully_confirmed: bool = True


@dataclass(frozen=True)
class Rule:
    rule_id: str
    passed: bool


@dataclass(frozen=True)
class Safety:
    trip_id: str = "trip-1"
    plan_revision: int = 1
    status: str = "pass"
    rule_results: tuple[Rule, ...] = ()


TRAILS = {
    t.trail_id: t
    for t in (
        TrailFacts("yose-mirror-lake", "Mirror Lake", "yose", 1.78, 192),
        TrailFacts(
            "yose-mist-vernal",
            "Mist Trail to Vernal Fall",
            "yose",
            2.96,
            1186,
            frozenset({"yose-vernal-footbridge"}),
        ),
        TrailFacts(
            "yose-vernal-footbridge",
            "Vernal Fall Footbridge",
            "yose",
            1.73,
            493,
            frozenset({"yose-mist-vernal"}),
        ),
        TrailFacts("acad-beehive", "Beehive Loop", "acad", 1.39, 536),
    )
}


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2027, 7, day, hour, minute, tzinfo=PDT)


def hike(trail_id: str, day: int, hour: int, minutes: int, **kw: object) -> Hike:
    t = TRAILS[trail_id]
    start = at(day, hour)
    base = Hike(
        trail_id,
        t.name,
        t.distance_miles,
        t.elevation_gain_ft,
        minutes,
        start,
        start + timedelta(minutes=minutes),
    )
    return replace(base, **kw)  # type: ignore[arg-type]


# Stay Jul 14-16 at Upper Pines: an arrival-day walk and one hike on the full day.
GOOD = Plan(
    "trip-1",
    (
        Day(date(2027, 7, 14), (hike("yose-mirror-lake", 14, 15, 60),)),
        Day(date(2027, 7, 15), (hike("yose-mist-vernal", 15, 8, 125),)),
    ),
)


def with_day15(*hikes: Hike) -> Plan:
    return replace(GOOD, days=(GOOD.days[0], Day(date(2027, 7, 15), hikes)))


OK_BOOKING, OK_SAFETY = Booking(), Safety()


def ids(
    plan: Plan, booking: Booking = OK_BOOKING, safety: Safety | None = OK_SAFETY
) -> list[str]:
    return review(plan, booking, safety, TRAILS).check_ids


# ---- The good plan ---------------------------------------------------------------------
def test_good_plan_passes() -> None:
    r = review(GOOD, Booking(), Safety(), TRAILS)
    assert r.verdict == "pass" and r.issues == ()


def test_reviewer_never_changes_the_plan() -> None:
    before = GOOD
    review(with_day15(hike("acad-beehive", 15, 8, 60)), Booking(), Safety(), TRAILS)
    assert GOOD == before


# ---- Ready to review -------------------------------------------------------------------
def test_booking_not_confirmed() -> None:
    assert ids(GOOD, booking=Booking(is_fully_confirmed=False)) == [
        "booking_not_confirmed"
    ]


@pytest.mark.parametrize(
    ("safety", "check"),
    [
        (None, "safety_missing"),
        (Safety(trip_id="trip-2"), "safety_wrong_plan"),
        (
            Safety(status="flag", rule_results=(Rule("storm_window", False),)),
            "safety_flagged",
        ),
        (Safety(plan_revision=2), "safety_old_revision"),
    ],
)
def test_safety_must_have_passed_for_this_plan(
    safety: Safety | None, check: str
) -> None:
    assert ids(GOOD, safety=safety) == [check]


# ---- Days ------------------------------------------------------------------------------
def test_missing_full_day() -> None:
    plan = replace(GOOD, days=(GOOD.days[0],))
    assert ids(plan) == ["missing_day"]


def test_arrival_and_departure_days_are_optional() -> None:
    plan = replace(GOOD, days=(GOOD.days[1],))  # only the full day
    assert ids(plan) == []


def test_day_outside_stay() -> None:
    extra = Day(date(2027, 7, 20), (hike("yose-vernal-footbridge", 20, 9, 70),))
    assert ids(replace(GOOD, days=(*GOOD.days, extra))) == ["day_outside_stay"]


def test_duplicate_day() -> None:
    again = Day(date(2027, 7, 15), (hike("yose-vernal-footbridge", 15, 14, 70),))
    assert "duplicate_day" in ids(replace(GOOD, days=(*GOOD.days, again)))


def test_empty_plan() -> None:
    plan = replace(GOOD, days=())
    assert set(ids(plan)) == {"empty_plan", "missing_day"}


# ---- Hikes -----------------------------------------------------------------------------
def test_unknown_trail() -> None:
    bad = replace(hike("yose-mirror-lake", 15, 8, 60), trail_id="mist-trail")
    assert ids(with_day15(bad)) == ["unknown_trail"]


def test_trail_in_the_other_park() -> None:
    assert ids(with_day15(hike("acad-beehive", 15, 8, 60))) == ["wrong_park"]


@pytest.mark.parametrize(
    ("field", "value", "flagged"),
    [
        ("distance_miles", 2.4, True),  # the NPS number, not ours: made up or stale
        ("elevation_gain_ft", 1000, True),
        ("distance_miles", 3.0, False),  # within 2% of 2.96
    ],
)
def test_numbers_must_match_trail_data(field: str, value: float, flagged: bool) -> None:
    h = hike("yose-mist-vernal", 15, 8, 125, **{field: value})
    assert ("numbers_dont_match" in ids(with_day15(h))) is flagged


def test_numbers_must_come_from_a_tool() -> None:
    h = hike("yose-mist-vernal", 15, 8, 125, provenance=Prov("planner LLM"))
    assert ids(with_day15(h)) == ["numbers_not_from_tool"]


def test_hike_listed_on_the_wrong_date() -> None:
    h = hike("yose-mist-vernal", 14, 8, 125)  # starts Jul 14, listed on Jul 15
    assert "wrong_date" in ids(with_day15(h))


def test_times_dont_add_up() -> None:
    h = hike("yose-mist-vernal", 15, 8, 125, est_duration_minutes=90)
    assert ids(with_day15(h)) == ["times_dont_add_up"]


def test_hikes_overlap_in_time() -> None:
    first = hike("yose-mist-vernal", 15, 8, 125)  # until 10:05
    second = replace(hike("yose-mirror-lake", 15, 10, 60))  # starts 10:00
    plan = replace(
        GOOD,
        days=(
            Day(date(2027, 7, 14), (hike("yose-vernal-footbridge", 14, 15, 70),)),
            Day(date(2027, 7, 15), (first, second)),
        ),
    )
    assert ids(plan) == ["hikes_overlap"]


def test_same_trail_twice_in_a_trip() -> None:
    plan = with_day15(hike("yose-mirror-lake", 15, 9, 60))  # also on Jul 14
    assert ids(plan) == ["repeated_trail"]


def test_two_trails_on_the_same_path_on_one_day() -> None:
    plan = with_day15(
        hike("yose-mist-vernal", 15, 8, 125), hike("yose-vernal-footbridge", 15, 13, 70)
    )
    assert ids(plan) == ["same_path_twice"]


# ---- Rounds and the user summary -------------------------------------------------------
def test_round_is_reported_and_rounds_left_counts_down() -> None:
    bad = with_day15(hike("acad-beehive", 15, 8, 60))
    assert (
        review(bad, Booking(), Safety(), TRAILS, round=1).rounds_left == MAX_ROUNDS - 1
    )
    last = review(bad, Booking(), Safety(), TRAILS, round=MAX_ROUNDS)
    assert last.verdict == "send_back" and last.rounds_left == 0


def test_unresolved_summary_lists_every_problem_in_plain_words() -> None:
    bad = with_day15(hike("acad-beehive", 15, 8, 60))
    r = review(bad, Booking(), None, TRAILS, round=3)
    text = r.unresolved_summary()
    assert "after 3 rounds of changes" in text
    assert "safety check" in text and "Beehive Loop" in text


def test_round_must_start_at_one() -> None:
    with pytest.raises(ValueError, match="round"):
        review(GOOD, Booking(), Safety(), TRAILS, round=0)


# ---- Trail data ------------------------------------------------------------------------
def test_reads_overlaps_from_csv(tmp_path: Path) -> None:
    f = tmp_path / "trails.csv"
    f.write_text(
        "trail_id,name,park_code,distance_miles,elevation_gain_ft,overlaps_with\n"
        "a,A,yose,1.0,10,b;c\n"
        "b,B,yose,2.0,20,\n",
        encoding="utf-8",
    )
    trails = load_trail_facts(f)
    assert (
        trails["a"].overlaps_with == {"b", "c"} and trails["b"].overlaps_with == set()
    )


@pytest.mark.skipif(
    not TRAILS_CSV.exists(), reason="trails.csv not on this branch yet (PR #7, #8)"
)
def test_real_trail_file_loads() -> None:
    trails = load_trail_facts()
    assert len(trails) == 30
    assert "yose-mist-nevada" in trails["yose-mist-vernal"].overlaps_with


# ---- Shared formats --------------------------------------------------------------------
def test_works_with_the_shared_formats() -> None:
    hp = pytest.importorskip(
        "schemas.hike_plan", reason="schemas/ not on this branch yet (PR #4)"
    )
    res = pytest.importorskip("schemas.reservation")
    sr = pytest.importorskip("schemas.safety_result")
    prov = {"source": "mcp:math_tools", "fetched_at": at(10, 9)}
    plan = hp.HikePlan(
        trip_id="trip-1",
        revision=1,
        days=[
            {
                "date": d.date,
                "hikes": [
                    {
                        "trail_id": h.trail_id,
                        "name": h.name,
                        "distance_miles": h.distance_miles,
                        "elevation_gain_ft": h.elevation_gain_ft,
                        "est_duration_minutes": h.est_duration_minutes,
                        "start_time": h.start_time,
                        "expected_return": h.expected_return,
                        "provenance": prov,
                    }
                    for h in d.hikes
                ],
            }
            for d in GOOD.days
        ],
        provenance={"source": "planner agent", "fetched_at": at(10, 9)},
    )
    booking = res.Reservation(
        trip_id="trip-1",
        confirmation_no="ABC123",
        campground_id=232447,
        site_name="031",
        arrival_date=date(2027, 7, 14),
        departure_date=date(2027, 7, 16),
        party_size=2,
        user_confirmed_fields=list(res.CONFIRMABLE_FIELDS),
        provenance={"source": "user booking email", "fetched_at": at(10, 9)},
    )
    safety = sr.SafetyResult(
        trip_id="trip-1",
        plan_revision=1,
        status="pass",
        rule_results=[{"rule_id": "daylight_buffer", "passed": True}],
        provenance={"source": "safety rules", "fetched_at": at(10, 9)},
    )
    result = review(plan, booking, safety, TRAILS)
    assert result.verdict == "pass"
    rr = pytest.importorskip("schemas.review_result")
    shared = rr.ReviewResult(**result.contract_fields("trip-1", 1, at(10, 9)))
    assert shared.verdict == "approved" and shared.reason is None


# ---- Review on #13: shared verdicts, things the Planner can't fix, winter numbers ------
def bad_plan() -> Plan:
    return with_day15(hike("acad-beehive", 15, 8, 60))  # wrong park


@pytest.mark.parametrize(
    ("round_no", "verdict"),
    [(1, "send_back"), (2, "send_back"), (3, "send_back"), (4, "escalate")],
)
def test_shared_verdict_send_back_on_rounds_1_to_3_then_escalate(
    round_no: int, verdict: str
) -> None:
    r = review(bad_plan(), Booking(), Safety(), TRAILS, round=round_no)
    assert r.shared_verdict == verdict


def test_shared_verdict_approved_when_nothing_is_wrong() -> None:
    assert review(GOOD, Booking(), Safety(), TRAILS).shared_verdict == "approved"


def test_no_forecast_yet_goes_straight_to_the_user() -> None:
    stale = Safety(status="flag", rule_results=(Rule("data_fresh", False),))
    r = review(GOOD, Booking(), stale, TRAILS, round=1)
    assert r.check_ids == ["data_out_of_date"]
    assert not r.planner_can_fix and r.shared_verdict == "escalate"
    assert "needs your attention" in r.unresolved_summary()


def test_unconfirmed_booking_goes_straight_to_the_user() -> None:
    r = review(GOOD, Booking(is_fully_confirmed=False), Safety(), TRAILS, round=1)
    assert r.shared_verdict == "escalate"


def test_a_fixable_safety_flag_with_stale_data_is_still_sent_back() -> None:
    both = Safety(
        status="flag",
        rule_results=(Rule("data_fresh", False), Rule("storm_window", False)),
    )
    r = review(GOOD, Booking(), both, TRAILS, round=1)
    assert r.check_ids == ["safety_flagged"] and r.shared_verdict == "send_back"


def test_reason_is_given_unless_approved() -> None:
    sent = review(bad_plan(), Booking(), Safety(), TRAILS, round=1)
    fields = sent.contract_fields("trip-1", 1, at(10, 9))
    assert fields["verdict"] == "send_back" and "different park" in str(
        fields["reason"]
    )
    final = review(bad_plan(), Booking(), Safety(), TRAILS, round=4)
    fields = final.contract_fields("trip-1", 4, at(10, 9))
    assert fields["verdict"] == "escalate" and "rounds of changes" in str(
        fields["reason"]
    )


GROVE = TrailFacts(
    "yose-grizzly-giant",
    "Grizzly Giant Loop",
    "yose",
    1.87,
    322,
    access_extra_months=frozenset({1, 2, 3, 4, 12}),
    access_extra_miles=4.0,
    access_extra_gain_ft=500,
)


def test_winter_access_walk_numbers_are_expected_in_winter() -> None:
    trails = {**TRAILS, GROVE.trail_id: GROVE}
    winter = Booking(arrival_date=date(2026, 12, 2), departure_date=date(2026, 12, 4))
    start = datetime(2026, 12, 3, 10, tzinfo=timezone(timedelta(hours=-8)))

    def plan(miles: float, gain: float) -> Plan:
        h = Hike(
            GROVE.trail_id,
            GROVE.name,
            miles,
            gain,
            200,
            start,
            start + timedelta(minutes=200),
        )
        return Plan("trip-1", (Day(date(2026, 12, 3), (h,)),))

    assert review(plan(5.87, 822), winter, Safety(), trails).verdict == "pass"
    base = review(plan(1.87, 322), winter, Safety(), trails)
    assert base.check_ids == ["numbers_dont_match"]
    assert "5.87 mi and 822 ft" in base.issues[0].message


def test_reads_access_walk_columns(tmp_path: Path) -> None:
    f = tmp_path / "trails.csv"
    f.write_text(
        "trail_id,name,park_code,distance_miles,elevation_gain_ft,overlaps_with,"
        "access_extra_months,access_extra_miles,access_extra_gain_ft\n"
        "yose-g,G,yose,1.87,322,,1;12,4.0,500\n",
        encoding="utf-8",
    )
    g = load_trail_facts(f)["yose-g"]
    assert g.miles_and_gain(12) == (5.87, 822) and g.miles_and_gain(7) == (1.87, 322)
