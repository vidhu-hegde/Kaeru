"""Helpers for the contract tests: load the example JSON files."""

import copy
import json
from pathlib import Path

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "contracts"

# file name (without .json) -> class name in schemas
EXAMPLES = {
    "watch": "Watch",
    "opening": "Opening",
    "reservation": "Reservation",
    "conditions": "Conditions",
    "hike_plan": "HikePlan",
    "safety_result": "SafetyResult",
    "check_in": "CheckIn",
    "alert": "Alert",
    "review_result": "ReviewResult",
    "user_profile": "UserProfile",
    "contact": "Contact",
    "confirmation_result": "ConfirmationResult",
    "event": "Event",
}


def load_example(name: str) -> dict:
    """Return a fresh copy of the valid example, so a test can break it safely."""
    return copy.deepcopy(
        json.loads((FIXTURE_DIR / f"{name}.json").read_text(encoding="utf-8"))
    )
