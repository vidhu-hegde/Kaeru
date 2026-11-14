"""Loop guard: stops agents from passing work back and forth forever.

Three separate protections, because each catches a different failure:
  1. Counters (in the graph): at most MAX_SEND_BACKS Reviewer send-backs and
     MAX_SAFETY_REPLANS Safety re-plans. These are the *expected* loops, and they are bounded.
  2. This guard: catches the *unexpected* ones. A Planner that returns the same plan after
     being told what to fix ("no progress"), two agents alternating with unchanged outputs
     ("ping-pong"), or too many steps in total.
  3. LangGraph's `recursion_limit`: a hard backstop in case a bug gets past 1 and 2.

The guard is a pure function over the list of steps, so it is easy to test and to replay.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass

from schemas import HikePlan

MAX_SEND_BACKS = 3  # same as schemas.MAX_SEND_BACKS (the proposal's "up to 3 times")
MAX_SAFETY_REPLANS = 3
MAX_STEPS = 30  # agent calls in one planning run
PING_PONG_CYCLES = 3  # A,B,A,B,A,B with nothing changing
RECURSION_LIMIT = 80  # LangGraph supersteps; far above anything a healthy run needs


@dataclass(frozen=True)
class Step:
    agent: str
    fingerprint: str  # a short hash of what the agent produced


@dataclass(frozen=True)
class GuardVerdict:
    tripped: bool
    reason: str = ""  # a short code: too_many_steps | no_progress | ping_pong


def fingerprint(*parts: object) -> str:
    raw = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


def plan_fingerprint(plan: HikePlan) -> str:
    """Identifies WHAT is planned (days, trails, times). Ignores the revision number and
    provenance, so the same plan with a new revision number is still 'the same plan'."""
    days = [
        (
            d.date.isoformat(),
            [
                (h.trail_id, h.start_time.isoformat(), h.expected_return.isoformat())
                for h in d.hikes
            ],
        )
        for d in plan.days
    ]
    return fingerprint(days)


def check(steps: Sequence[Step]) -> GuardVerdict:
    if len(steps) > MAX_STEPS:
        return GuardVerdict(True, "too_many_steps")

    planner_prints = [s.fingerprint for s in steps if s.agent == "trip_planner"]
    if len(planner_prints) != len(set(planner_prints)):
        return GuardVerdict(True, "no_progress")

    window = 2 * PING_PONG_CYCLES
    if len(steps) >= window:
        tail = steps[-window:]
        a, b = tail[0], tail[1]
        alternating = all(tail[i] == (a if i % 2 == 0 else b) for i in range(window))
        if alternating and a.agent != b.agent:
            return GuardVerdict(True, "ping_pong")
    return GuardVerdict(False)
