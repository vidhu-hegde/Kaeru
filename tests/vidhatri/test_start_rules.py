"""The late-hiker timer runs on when the hiker REALLY starts (Supriya's review of #53):
no false alarm for a late start, no missed alarm for a wrong day."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone

import pytest
from orch_helpers import REF, to_plan_ready
from test_checkpoint_and_real_agents import at, real_checkin_orch

from orchestrator import TripStatus
from orchestrator.api_view import allowed_actions
from orchestrator.service import WrongStatus
from orchestrator.start_rules import StartRefused, plan_start

S = TripStatus
PST = timezone(timedelta(hours=-8))
DAY = date(2026, 12, 4)
START = datetime(2026, 12, 4, 8, 0, tzinfo=PST)
RETURN = datetime(2026, 12, 4, 9, 15, tzinfo=PST)
SUNSET = datetime(2026, 12, 4, 16, 55, tzinfo=PST)


def plan(now, sunset=SUNSET):
    return plan_start(DAY, START, RETURN, sunset, now)


# ---- the rules on their own ----------------------------------------------------------------
def test_an_on_time_start_changes_nothing():
    p = plan(START)
    assert (p.start_time, p.expected_return_at, p.delay) == (
        START,
        RETURN,
        timedelta(0),
    )


def test_a_late_start_moves_the_return_by_the_same_delay():
    now = START + timedelta(minutes=90)
    p = plan(now)
    assert p.start_time == now
    assert p.expected_return_at == RETURN + timedelta(minutes=90)
    assert p.expected_return_at - p.start_time == RETURN - START  # the same walk


def test_an_early_start_keeps_the_planned_return():
    now = START - timedelta(hours=1)
    p = plan(now)
    assert (p.start_time, p.expected_return_at) == (now, RETURN)


def test_a_late_start_that_ends_after_sunset_is_refused_in_plain_words():
    with pytest.raises(
        StartRefused, match=r"after sunset \(4:55 pm\).*earlier or shorter"
    ):
        plan(datetime(2026, 12, 4, 15, 50, tzinfo=PST))  # back about 5:05 pm


def test_back_exactly_at_sunset_is_allowed():
    now = SUNSET - (RETURN - START)  # back exactly at sunset
    assert plan(now).expected_return_at == SUNSET


def test_the_sunset_check_only_applies_to_a_late_start():
    """An on-time hike keeps its plan, even if the plan itself ends near dark: Safety decided that."""
    assert (
        plan(START, sunset=RETURN - timedelta(minutes=5)).expected_return_at == RETURN
    )


def test_tomorrows_hike_cannot_start_today():
    with pytest.raises(StartRefused, match="planned for Friday, December 4"):
        plan(datetime(2026, 12, 3, 20, 0, tzinfo=PST))


def test_a_hike_whose_day_has_passed_must_be_planned_again():
    with pytest.raises(StartRefused, match="has passed"):
        plan(datetime(2026, 12, 5, 8, 0, tzinfo=PST))


def test_the_day_is_the_park_day_not_the_server_day():
    # 5 pm in the park on Dec 3 is already Dec 4 in UTC: still the day before in the park.
    now = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
    with pytest.raises(StartRefused, match="planned for"):
        plan(now)
    # 11 pm on Dec 4 in the park is Dec 5 in UTC: still the right day in the park.
    late = datetime(2026, 12, 5, 7, 0, tzinfo=UTC)
    assert plan(late, sunset=None).start_time == late


# ---- through the Orchestrator and the real Check-in Monitor --------------------------------
def _ready():
    orch, _, monitor, sink = real_checkin_orch()
    to_plan_ready(orch)
    return orch, monitor, sink


def test_a_late_start_runs_the_timer_on_the_real_start():
    orch, monitor, sink = _ready()
    real_start = START + timedelta(hours=3)  # 11:00, three hours late
    at(orch, real_start)
    orch.start_hike("t-1", REF)
    record = monitor.store.get(f"t-1|{REF}")
    assert (
        record.details.start_time == real_start
    )  # the alert says when they really left
    assert record.expected_return_at == RETURN + timedelta(hours=3)
    assert (
        orch.get("t-1").check_ins[REF].expected_return_at == record.expected_return_at
    )

    # Past the PLANNED return and its grace: the old behaviour alerted contacts here.
    at(orch, RETURN + timedelta(minutes=61))
    orch.tick_checkins()
    assert sink.messages == []
    assert orch.get("t-1").status == S.HIKE_ACTIVE

    # Past the SHIFTED return and its grace: now they are late.
    at(orch, record.expected_return_at + timedelta(minutes=61))
    orch.tick_checkins()
    assert [m.kind for m in sink.messages][-1] == "late_hiker"


def test_starting_tomorrows_hike_today_is_refused_and_starts_nothing():
    orch, monitor, sink = _ready()
    at(orch, datetime(2026, 12, 3, 12, 0, tzinfo=PST))
    with pytest.raises(WrongStatus, match="You can start it on that day"):
        orch.start_hike("t-1", REF)
    assert orch.get("t-1").status == S.PLAN_READY
    assert orch.get("t-1").check_ins == {}
    assert monitor.store.get(f"t-1|{REF}") is None and sink.messages == []


def test_the_start_button_is_offered_only_when_a_hike_can_start_now():
    orch, _, _ = _ready()
    trip = orch.get("t-1")
    assert "start_hike" in allowed_actions(trip)  # no clock given: the plan alone
    assert "start_hike" not in allowed_actions(
        trip, datetime(2026, 12, 3, 12, tzinfo=PST)
    )
    assert "start_hike" in allowed_actions(trip, START)
    assert "start_hike" not in allowed_actions(
        trip, datetime(2026, 12, 4, 16, tzinfo=PST)
    )


@pytest.mark.parametrize(
    ("hour", "minute", "text"),
    [(0, 0, "12:00 am"), (9, 5, "9:05 am"), (12, 5, "12:05 pm"), (16, 55, "4:55 pm")],
)
def test_the_clock_wording_is_the_same_on_every_system(hour, minute, text):
    from orchestrator.start_rules import _clock

    assert _clock(datetime(2026, 12, 4, hour, minute, tzinfo=PST)) == text
