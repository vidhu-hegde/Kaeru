"""Per-agent LLM policy: which model, how long, and which tools each agent may use.

The tool allow-list is the strongest prompt-injection defence we have (CLAUDE.md: the runner
has a tool allow-list). An agent that reads untrusted text has an EMPTY list, so even a model
that was fully tricked cannot call anything. The Confirmation Reader, Notifier, Intake and the
Safety explainer all have no tools.

Code-only agents (Orchestrator, Availability Monitor, Conditions) have no policy at all: asking
the runner to call the LLM for them is an error.
"""

from __future__ import annotations

from dataclasses import dataclass

# Model IDs for the Claude 5 family.
SONNET = "claude-sonnet-5-5"
HAIKU = "claude-haiku-5-5"

# Name of the always-allowed internal tool used to get structured output (see runner).
STRUCTURED_OUTPUT_TOOL = "emit_result"

# MCP tools from tools/TOOLS.md that the Planner may call. The numbers come from these, never
# from the LLM. get_conditions and weather_window_score are the Conditions agent's.
PLANNER_TOOLS = frozenset(
    {
        "list_trails",
        "hike_times",
        "sun_times",
        "daylight_left",
        "driving_time",
        "weather_window_score",
    }
)


@dataclass(frozen=True)
class AgentPolicy:
    agent: str
    model: str
    allowed_tools: frozenset[str] = frozenset()
    max_tokens: int = 1024
    timeout_s: float = 30.0
    retries: int = 2  # extra attempts after the first, for transient errors


POLICIES: dict[str, AgentPolicy] = {
    p.agent: p
    for p in (
        AgentPolicy("intake", SONNET, max_tokens=800),
        AgentPolicy("notifier", HAIKU, max_tokens=300),
        AgentPolicy("confirmation_reader", SONNET, max_tokens=1200),
        AgentPolicy(
            "trip_planner", SONNET, PLANNER_TOOLS, max_tokens=4000, timeout_s=90.0
        ),
        AgentPolicy("safety_explainer", HAIKU, max_tokens=500),
        AgentPolicy("reviewer", SONNET, max_tokens=1200),
        AgentPolicy("checkin_messenger", HAIKU, max_tokens=400),
    )
}
