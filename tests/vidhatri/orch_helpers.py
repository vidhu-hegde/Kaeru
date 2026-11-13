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
