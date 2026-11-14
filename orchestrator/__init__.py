"""The Orchestrator: trip state machine, routing table, event triggers, planning graph.

Start with `Orchestrator(make_stub_agents())` to run the whole flow on fake data.
"""

from .agents import (
    AgentName,
    Agents,
    AvailabilityBlocked,
    DataUnavailable,
    PlannerRequest,
)
from .escalation import EscalationReason
from .routing import ROUTES, next_agent, render_table
from .service import Applied, Orchestrator, OrchestratorError, UnknownTrip, WrongStatus
from .status import TRANSITIONS, InvalidTransition, TripStatus
from .stubs import make_stub_agents

__all__ = [
    "ROUTES",
    "TRANSITIONS",
    "AgentName",
    "Agents",
    "Applied",
    "AvailabilityBlocked",
    "DataUnavailable",
    "EscalationReason",
    "InvalidTransition",
    "Orchestrator",
    "OrchestratorError",
    "PlannerRequest",
    "TripStatus",
    "UnknownTrip",
    "WrongStatus",
    "make_stub_agents",
    "next_agent",
    "render_table",
]
