"""What the web API returns for a trip: the TripView, and which buttons the page may offer.

The API (docs/api.md) is a thin layer over the Orchestrator. This file is the one place that says
what the web app sees, so the fake responses in `docs/api_examples/` come from it and a test keeps
them from drifting.

    python -m orchestrator.api_view --write-examples     # rebuild docs/api_examples/
"""

from __future__ import annotations

import argparse
import json
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any

from . import fakes
from .plan_notes import plan_notes
from .service import Orchestrator, hike_refs
from .start_rules import StartRefused, plan_start
from .state import TripRecord
from .status import TripStatus
from .stubs import StubMonitor, make_stub_agents

S = TripStatus
EXAMPLES = Path(__file__).resolve().parents[1] / "docs" / "api_examples"

# What a page may offer in each status. `start_hike` is added only when the service would accept
# it (see `allowed_actions`). Cancelling is not offered while a hike is running: it would stop the
# late-hiker alert, so the hiker checks in first.
_ACTIONS: dict[TripStatus, tuple[str, ...]] = {
    S.INTAKE: ("send_message", "cancel"),
    S.WATCHING: ("submit_booking_email", "cancel"),
    S.OPENING_FOUND: ("cancel",),
    S.AWAITING_BOOKING: ("submit_booking_email", "cancel"),
    S.READING_EMAIL: ("cancel",),
    S.AWAITING_CONFIRMATION: ("confirm", "cancel"),
    S.CONFIRMED: ("cancel",),
    S.PLANNING: ("cancel",),
    S.SAFETY_CHECK: ("cancel",),
    S.REVIEW: ("cancel",),
    S.PLAN_READY: ("replan", "finish", "cancel"),
    S.HIKE_ACTIVE: ("check_in", "extend_return"),
    S.OVERDUE: ("check_in", "extend_return"),
    S.ESCALATED: ("resolve_escalation", "cancel"),
    S.COMPLETED: (),
    S.CANCELLED: (),
}


def can_start_hike(trip: TripRecord, now: datetime | None = None) -> bool:
    """The same conditions the service checks before it starts a hike. With `now`, at least one
    hike must also be startable at this moment (its own day, and back before sunset)."""
    return bool(
        trip.status == S.PLAN_READY
        and trip.plan is not None
        and trip.reservation is not None
        and trip.reservation.is_fully_confirmed
        and trip.profile is not None
        and trip.contacts  # no emergency contact, no "Start hike"
        and trip.review is not None
        and trip.review.verdict == "approved"
        and trip.review.plan_revision == trip.plan.revision
        and trip.conditions
        and (now is None or _some_hike_startable(trip, now))
    )


def _some_hike_startable(trip: TripRecord, now: datetime) -> bool:
    assert trip.plan is not None
    for day in trip.plan.days:
        sun = next((c for c in trip.conditions if c.date == day.date), None)
        for hike in day.hikes:
            try:
                plan_start(
                    day.date,
                    hike.start_time,
                    hike.expected_return,
                    sun.sunset if sun else None,
                    now,
                )
            except StartRefused:
                continue
            return True
    return False


def can_extend_return(trip: TripRecord) -> bool:
    """The return time can move only until contacts have been alerted (the Check-in Monitor's
    rule). After that the hiker taps "I'm back" so they get an all-clear."""
    return any(
        c.status in ("pending", "overdue") and c.checked_in_at is None
        for c in trip.check_ins.values()
    )


def allowed_actions(trip: TripRecord, now: datetime | None = None) -> list[str]:
    actions = list(_ACTIONS[trip.status])
    if can_start_hike(trip, now):
        actions.insert(0, "start_hike")
    if "extend_return" in actions and not can_extend_return(trip):
        actions.remove("extend_return")
    return actions


def _dump(value: Any) -> Any:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def trip_view(
    trip: TripRecord,
    now: datetime | None = None,
    *,
    contact_warnings: Sequence[str] = (),
    start_blocked: bool = False,
) -> dict[str, Any]:
    """The whole TripView. Contacts are a reference and a name only: phone numbers never leave
    the server. With `now`, `allowed_actions` also knows whether a hike can start right now.
    `contact_warnings` names contacts a late-hiker alert cannot reach, and `start_blocked` (no
    contact can be reached) takes `start_hike` away; the Orchestrator works both out."""
    actions = allowed_actions(trip, now)
    if start_blocked and "start_hike" in actions:
        actions.remove("start_hike")
    return {
        "trip_id": trip.trip_id,
        "status": trip.status.value,
        "updated_at": trip.updated_at.isoformat() if trip.updated_at else None,
        "allowed_actions": actions,
        "profile": _dump(trip.profile),
        "emergency_contacts": [c.model_dump(mode="json") for c in trip.contacts],
        "contact_warnings": list(contact_warnings),
        "watch": _dump(trip.watch),
        "opening": _dump(trip.opening),
        "pending_confirmation": _dump(trip.pending),
        "reservation": _dump(trip.reservation),
        "plan": _dump(trip.plan),
        "safety": _dump(trip.safety),
        "plan_notes": plan_notes(trip.safety, trip.plan),
        "review": _dump(trip.review),
        "escalation": _dump(trip.escalation),
        "check_ins": {ref: _dump(c) for ref, c in trip.check_ins.items()},
    }


def example_views() -> dict[str, dict[str, Any]]:
    """The four main pages, produced by the real Orchestrator on fake data."""
    orch = Orchestrator(
        make_stub_agents(monitor=StubMonitor([fakes.make_opening()])),
        clock=lambda: fakes.NOW,
    )
    orch.create_trip("t-1")
    orch.handle_intake("t-1", "Upper Pines in early December")
    out = {"watching": trip_view(orch.get("t-1"))}
    orch.poll_availability()
    orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    out["awaiting_confirmation"] = trip_view(orch.get("t-1"))
    orch.confirm("t-1", list(fakes.ALL_FIELDS))
    out["plan_ready"] = trip_view(orch.get("t-1"))
    first = orch.get("t-1").plan.days[0].hikes[0]
    orch.clock = lambda: first.start_time  # a hike only starts on its own day
    orch.start_hike("t-1", hike_refs(orch.get("t-1").plan)[0])
    out["hike_active"] = trip_view(orch.get("t-1"))
    return out


def render_examples() -> dict[str, str]:
    return {
        f"trip_{name}.json": json.dumps(view, indent=2) + "\n"
        for name, view in example_views().items()
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-examples", action="store_true")
    args = parser.parse_args()
    if not args.write_examples:
        parser.print_help()
        return
    EXAMPLES.mkdir(parents=True, exist_ok=True)
    for name, text in render_examples().items():
        (EXAMPLES / name).write_text(text, encoding="utf-8")
        print("wrote", EXAMPLES / name)


if __name__ == "__main__":
    main()
