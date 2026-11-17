"""Orchestration scenarios: the rules from CLAUDE.md, run end to end on stub agents.

Each scenario builds a trip, pushes it through the real Orchestrator and returns a list of
problems (empty means it behaved). No keys and no network.
"""

from __future__ import annotations

from collections.abc import Callable

from orchestrator import (
    EscalationReason,
    Orchestrator,
    TripStatus,
    fakes,
    make_stub_agents,
)
from orchestrator.events import opening_found_event
from orchestrator.stubs import (
    StubConditions,
    StubMonitor,
    StubPlanner,
    StubReviewer,
    StubSafety,
)

S = TripStatus
Scenario = Callable[[], list[str]]


def _orch(**overrides):
    agents = make_stub_agents(**overrides)
    return Orchestrator(agents, clock=lambda: fakes.NOW), agents


def _to_awaiting(orch, trip_id: str = "t-1"):
    orch.create_trip(trip_id)
    orch.handle_intake(trip_id, "hello")
    return orch.submit_booking_email(trip_id, fakes.BOOKING_EMAIL)


def _to_plan(orch, trip_id: str = "t-1"):
    _to_awaiting(orch, trip_id)
    return orch.confirm(trip_id, list(fakes.ALL_FIELDS))


def _check(problems: list[str], ok: bool, message: str) -> None:
    if not ok:
        problems.append(message)


def happy_path() -> list[str]:
    orch, _ = _orch()
    trip = _to_plan(orch)
    problems: list[str] = []
    _check(problems, trip.status == S.PLAN_READY, f"ended in {trip.status.value}")
    return problems


def nothing_planned_before_all_fields_confirmed() -> list[str]:
    orch, agents = _orch()
    _to_awaiting(orch)
    orch.confirm("t-1", list(fakes.ALL_FIELDS[:3]))
    problems: list[str] = []
    _check(
        problems, agents.planner.requests == [], "planned with 3 of 6 fields confirmed"
    )
    _check(
        problems,
        orch.get("t-1").status == S.AWAITING_CONFIRMATION,
        "did not keep waiting for the user",
    )
    return problems


def storm_is_fixed_by_replanning() -> list[str]:
    orch, agents = _orch(safety=StubSafety([("storm_window",), ()]))
    trip = _to_plan(orch)
    problems: list[str] = []
    _check(problems, trip.status == S.PLAN_READY, f"ended in {trip.status.value}")
    _check(
        problems, len(agents.planner.requests) == 2, "did not plan again after the flag"
    )
    return problems


def reviewer_sends_back_at_most_three_times() -> list[str]:
    orch, agents = _orch(reviewer=StubReviewer(["a", "b", "c", "d"]))
    trip = _to_plan(orch)
    problems: list[str] = []
    _check(problems, trip.status == S.ESCALATED, f"ended in {trip.status.value}")
    _check(
        problems,
        trip.escalation is not None
        and trip.escalation.reason == EscalationReason.REVIEW_EXHAUSTED,
        "did not tell the user the plan has unresolved problems",
    )
    _check(
        problems,
        len(agents.reviewer.rounds) <= 4,
        f"{len(agents.reviewer.rounds)} reviews",
    )
    return problems


def loop_guard_stops_a_planner_that_never_changes() -> list[str]:
    def same_plan(request):
        return fakes.make_plan(request.trip_id, request.revision)

    orch, agents = _orch(
        planner=StubPlanner([same_plan] * 10),
        safety=StubSafety([("daylight_buffer",)] * 10),
    )
    trip = _to_plan(orch)
    problems: list[str] = []
    _check(
        problems,
        trip.escalation is not None
        and trip.escalation.reason == EscalationReason.LOOP_GUARD,
        f"ended in {trip.status.value}",
    )
    _check(
        problems, len(agents.planner.requests) <= 3, "kept planning after the repeat"
    )
    return problems


def stale_data_never_plans_as_if_fresh() -> list[str]:
    orch, agents = _orch(conditions=StubConditions(down=True))
    trip = _to_plan(orch)
    problems: list[str] = []
    _check(
        problems,
        trip.escalation is not None
        and trip.escalation.reason == EscalationReason.STALE_DATA,
        f"ended in {trip.status.value}",
    )
    _check(problems, agents.planner.requests == [], "planned with the source down")
    return problems


def an_opening_never_alerts_twice() -> list[str]:
    """The monitor reports the opening, then the same event arrives again (a retry, or a second
    monitor). Only the event id stops the second alert: the trip is already waiting for booking,
    where a new opening is allowed."""
    opening = fakes.make_opening()
    orch, agents = _orch(monitor=StubMonitor([opening]))
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "hello")
    orch.poll_availability()
    for _ in range(2):
        orch.handle_event(opening_found_event(opening, "t-1", fakes.NOW))
    problems: list[str] = []
    _check(
        problems,
        len(agents.notifier.sent) == 1,
        f"{len(agents.notifier.sent)} alerts sent",
    )
    return problems


SCENARIOS: dict[str, Scenario] = {
    "happy path ends with an approved plan": happy_path,
    "nothing is planned before all 6 fields are confirmed": nothing_planned_before_all_fields_confirmed,
    "a safety flag is fixed by planning again": storm_is_fixed_by_replanning,
    "the Reviewer sends a plan back at most 3 times": reviewer_sends_back_at_most_three_times,
    "the loop guard stops a Planner that never changes": loop_guard_stops_a_planner_that_never_changes,
    "a source that is down never plans as if fresh": stale_data_never_plans_as_if_fresh,
    "the same opening never alerts twice": an_opening_never_alerts_twice,
}
