"""Notes to show with a plan that passed Safety (CLAUDE.md: numbers come from code).

Safety lets a hike pass with a warning, for example "thunderstorms are possible right after
you are back" or "icy footing". The warning lives in the `values` of the stored rule result;
this turns it into the user's words with Safety's own fixed templates, so the API can show it
beside the plan. Nothing here asks an LLM.
"""

from __future__ import annotations

from agents.safety.checker import SafetyCheck
from agents.safety.explain import warnings_text
from agents.safety.rules import RuleResult
from schemas import HikePlan, SafetyResult


def plan_notes(safety: SafetyResult | None, plan: HikePlan | None) -> str | None:
    """The warnings text for a safety result, or None when there is nothing to say."""
    if safety is None:
        return None
    check = SafetyCheck(
        safety.status,
        tuple(
            RuleResult(r.rule_id, r.passed, dict(r.values)) for r in safety.rule_results
        ),
    )
    names = {h.trail_id: h.name for d in plan.days for h in d.hikes} if plan else None
    return warnings_text(check, names)
