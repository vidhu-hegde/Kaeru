"""Safety Checker (Workstream 5). Rules: agents/safety/RULES.md.

from agents.safety import check_plan, explain, load_trails, Profile
"""

from .checker import SafetyCheck, check_plan
from .explain import explain
from .rules import Profile, RuleResult
from .trails import Trail, load_trails

__all__ = [
    "Profile",
    "RuleResult",
    "SafetyCheck",
    "Trail",
    "check_plan",
    "explain",
    "load_trails",
]
