"""Daily housekeeping: a watch that ran out ends its trip, and unfinished Intake chats go."""

from __future__ import annotations

import asyncio
from datetime import date, timedelta

import pytest
from orch_helpers import to_plan_ready

from agents.intake import InMemoryStore, IntakeAgent
from orchestrator import Orchestrator, TripStatus, fakes, make_stub_agents
from orchestrator.scheduler import Scheduler
from orchestrator.stubs import StubIntake

S = TripStatus
LAST_DAY = fakes.make_watch().end_date  # 2026-12-06


class Clock:
    def __init__(self) -> None:
        self.now = fakes.NOW

    def __call__(self):
        return self.now

    def on(self, day: date) -> None:
        self.now = fakes.NOW.replace(year=day.year, month=day.month, day=day.day)


def _watching():
    intake = StubIntake()
    clock = Clock()
    orch = Orchestrator(make_stub_agents(intake=intake), clock=clock)
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hi")
    assert orch.get("t-1").status == S.WATCHING
    return orch, intake, clock


def test_a_watch_that_has_not_ended_keeps_its_trip():
    orch, _, clock = _watching()
    clock.on(LAST_DAY)  # the last day wanted is still today
    assert orch.expire_watches() == []
    assert orch.get("t-1").status == S.WATCHING


def test_one_day_of_margin_after_the_last_day():
    orch, _, clock = _watching()
    clock.on(
        LAST_DAY + timedelta(days=1)
    )  # the campground may still be on the last day
    assert orch.expire_watches() == []
    assert orch.get("t-1").status == S.WATCHING


def test_a_watch_that_ran_out_ends_its_trip_and_intake_forgets_it():
    orch, intake, clock = _watching()
    clock.on(LAST_DAY + timedelta(days=2))
    assert orch.expire_watches() == ["t-1"]
    assert orch.get("t-1").status == S.CANCELLED
    assert intake.forgotten == ["t-1"]
    assert orch.expire_watches() == []  # nothing left to end: safe to run every day


def test_only_trips_that_are_still_watching_are_ended():
    orch = Orchestrator(make_stub_agents(), clock=Clock())
    to_plan_ready(orch)  # has a watch from the past, but a plan and a booking
    orch.clock = lambda: fakes.NOW + timedelta(days=400)
    assert orch.expire_watches() == []
    assert orch.get("t-1").status == S.PLAN_READY


def test_housekeeping_also_asks_intake_to_delete_unfinished_chats():
    orch, intake, _ = _watching()
    assert orch.housekeeping() == {"watches_ended": 0, "chats_deleted": 0}
    assert intake.cleanups == 1


def test_a_failing_watch_step_does_not_stop_the_chat_cleanup():
    orch, intake, _ = _watching()

    def boom():
        raise RuntimeError("store down")

    orch.expire_watches = boom  # type: ignore[method-assign]
    with pytest.raises(RuntimeError):
        orch.housekeeping()
    assert intake.cleanups == 1


def test_the_real_intake_loses_a_chat_nobody_finished_in_30_days():
    clock = Clock()
    store = InMemoryStore(clock=clock)
    real = IntakeAgent(store=store, clock=clock)
    orch = Orchestrator(make_stub_agents(intake=real), clock=clock)
    orch.create_trip("t-1", user_id="u-1")
    orch.handle_intake("t-1", "hello")
    orch.handle_intake("t-1", "Maya")  # the name is saved in the unfinished chat
    assert store.get("t-1") is not None
    clock.now += timedelta(days=29)
    assert orch.housekeeping()["chats_deleted"] == 0
    assert store.get("t-1") is not None
    clock.now += timedelta(days=2)
    assert orch.housekeeping()["chats_deleted"] == 1
    assert store.get("t-1") is None


def test_the_scheduler_runs_housekeeping_and_a_failure_never_stops_it():
    orch, _, _ = _watching()
    scheduler = Scheduler(
        orch, checkins_every=60, availability_every=60, housekeeping_every=0.01
    )

    def boom():
        raise RuntimeError("down")

    orch.housekeeping = boom  # type: ignore[method-assign]

    async def run():
        scheduler.start()
        await asyncio.sleep(0.15)
        await scheduler.stop()

    asyncio.run(run())
    assert scheduler.runs["housekeeping"] >= 2
    assert scheduler.failures["housekeeping"] == scheduler.runs["housekeeping"]


def test_the_planner_may_call_the_weather_score_tool():
    from llm.policy import PLANNER_TOOLS

    assert "weather_window_score" in PLANNER_TOOLS
