"""Helpers shared by the orchestration tests (imported as `orch_helpers`)."""

from __future__ import annotations

from orchestrator import Orchestrator, fakes

REF = "2026-12-04|yose-mirror-lake"  # the hike the stub Planner proposes first


def to_awaiting_confirmation(orch: Orchestrator, trip_id: str = "t-1"):
    orch.create_trip(trip_id)
    orch.handle_intake(trip_id, "hello")
    return orch.submit_booking_email(trip_id, fakes.BOOKING_EMAIL)


def to_plan_ready(orch: Orchestrator, trip_id: str = "t-1"):
    to_awaiting_confirmation(orch, trip_id)
    return orch.confirm(trip_id, list(fakes.ALL_FIELDS))


def start_on_time(orch: Orchestrator, trip_id: str = "t-1", ref: str = REF):
    """Start the hike when the plan says it starts. A hike may only start on its own day, so
    tests that are not about the start rules move the Orchestrator's clock to the planned start.
    With no plan, or a hike that is not in it, the call is made as it is (and is refused)."""
    plan = orch.get(trip_id).plan
    hike = next(
        (
            h
            for d in (plan.days if plan else ())
            for h in d.hikes
            if f"{d.date.isoformat()}|{h.trail_id}" == ref
        ),
        None,
    )
    if hike is not None:
        when = hike.start_time
        orch.clock = lambda: when
        orch.graph.clock = lambda: when
    return orch.start_hike(trip_id, ref)
