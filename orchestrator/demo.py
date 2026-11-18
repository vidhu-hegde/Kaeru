"""Run the whole app flow on fake data and print what happens. No keys, no network.

python -m orchestrator.demo            # the happy path
python -m orchestrator.demo --storm    # Safety flags the plan; the Planner fixes it
python -m orchestrator.demo --loop     # the Reviewer keeps sending the plan back
"""

from __future__ import annotations

import argparse

from . import fakes
from .service import Orchestrator, hike_refs
from .stubs import StubMonitor, StubReviewer, StubSafety, make_stub_agents


def run(storm: bool = False, loop: bool = False) -> Orchestrator:
    overrides: dict = {"monitor": StubMonitor([fakes.make_opening()])}
    if storm:
        overrides["safety"] = StubSafety([("storm_window",), ()])
    if loop:
        overrides["reviewer"] = StubReviewer(["fix A", "fix B", "fix C", "still wrong"])
    orch = Orchestrator(make_stub_agents(**overrides), clock=lambda: fakes.NOW)

    def show(title: str) -> None:
        trip = orch.get("t-1")
        print(f"{title:<34} -> status: {trip.status.value}")

    orch.create_trip("t-1")
    show("create trip")
    orch.handle_intake("t-1", "Upper Pines in early December")
    show("intake done, watching")
    orch.poll_availability()
    show("opening found, alert sent")
    orch.submit_booking_email("t-1", fakes.BOOKING_EMAIL)
    show("booking email read")
    orch.confirm("t-1", list(fakes.ALL_FIELDS[:3]))
    show("user confirms 3 of 6 fields")
    orch.confirm("t-1", list(fakes.ALL_FIELDS[3:]))
    show("user confirms the rest")
    trip = orch.get("t-1")
    if trip.escalation:
        print(f"\nESCALATED ({trip.escalation.reason}): {trip.escalation.message}")
    else:
        ref = hike_refs(trip.plan)[0]  # the plan may have changed after a safety flag
        # A hike can only start on its own day: the demo clock moves to the planned start.
        planned = next(
            h.start_time
            for d in trip.plan.days
            for h in d.hikes
            if f"{d.date.isoformat()}|{h.trail_id}" == ref
        )
        orch.clock = orch.graph.clock = lambda: planned
        orch.start_hike("t-1", ref)
        show("hike started")
        orch.check_in("t-1", ref)
        show("hiker checked in")
    print("\nstatus path :", " > ".join(s.value for _, s in orch.get("t-1").history))
    print("events      :", ", ".join(orch.events.types("t-1")))
    return orch


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--storm", action="store_true")
    parser.add_argument("--loop", action="store_true")
    args = parser.parse_args()
    run(storm=args.storm, loop=args.loop)


if __name__ == "__main__":
    main()
