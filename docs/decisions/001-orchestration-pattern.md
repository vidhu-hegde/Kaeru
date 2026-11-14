# 001 — Hub-and-spoke orchestration for planning, events for everything else

**Owner:** Vidhatri · **Status:** accepted · **Code:** `orchestrator/`

## Context
The proposal asks us to compare *orchestration* (fixed steps under a coordinator) with
*choreography* (agents reacting to events). Some work has a fixed order and a bounded loop
(booking email -> confirm -> conditions -> plan -> safety -> review). Other work is triggered
from the outside at unpredictable times (a campsite opens, a hike starts, a hiker is late).

## Decision
- **Planning is orchestrated.** One LangGraph graph (`orchestrator/graph.py`) runs the steps in
  order, with a human approval `interrupt` and bounded loops. The Orchestrator only routes: it never
  plans, reads an email or talks to the user (CLAUDE.md).
- **Everything triggered from outside is event-driven.** The Availability Monitor and the
  Check-in timer run on schedules outside the graph and send typed `Event`s; the Orchestrator
  applies each once (`handle_event`).
- **The routing table is data** (`orchestrator/routing.py`), and the README table is generated
  from it, so the documentation cannot drift from the code.

## Why not one big graph or all events?
A single graph would have to keep running for weeks while it waits for a cancellation. All events
would make the bounded review loop hard to prove. Splitting by *who decides the order* keeps each
half simple and gives us a real comparison for the report.

## Consequences
Two ways to start work (graph entry points and events) must stay consistent. `EVENT_TRIGGERS`
is asserted to cover every event type in `schemas/`, and `ReservationConfirmed` is announced once
whichever path started the run.
