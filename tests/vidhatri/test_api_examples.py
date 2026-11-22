"""The fake API responses in docs/api_examples/ must keep matching the shared formats."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from orchestrator.api_view import render_examples
from orchestrator.status import TripStatus
from schemas import (
    CheckIn,
    HikePlan,
    Opening,
    Reservation,
    ReviewResult,
    SafetyResult,
    UserProfile,
    Watch,
)

EXAMPLES = Path(__file__).resolve().parents[2] / "docs" / "api_examples"
SHARED = {
    "profile": UserProfile,
    "watch": Watch,
    "opening": Opening,
    "reservation": Reservation,
    "plan": HikePlan,
    "safety": SafetyResult,
    "review": ReviewResult,
}
VIEW_KEYS = {
    "trip_id",
    "status",
    "updated_at",
    "allowed_actions",
    "profile",
    "emergency_contacts",
    "contact_warnings",
    "watch",
    "opening",
    "pending_confirmation",
    "reservation",
    "plan",
    "safety",
    "plan_notes",
    "review",
    "escalation",
    "check_ins",
}


@pytest.mark.parametrize(
    "path", sorted(EXAMPLES.glob("trip_*.json")), ids=lambda p: p.stem
)
def test_example_matches_shared_formats(path: Path) -> None:
    view = json.loads(path.read_text())
    assert set(view) == VIEW_KEYS
    assert TripStatus(view["status"])
    for key, model in SHARED.items():
        if view[key] is not None:
            model.model_validate(view[key])
    for check_in in view["check_ins"].values():
        CheckIn.model_validate(check_in)


def test_there_is_an_example_for_each_main_page() -> None:
    names = {p.stem for p in EXAMPLES.glob("trip_*.json")}
    assert names == {
        "trip_watching",
        "trip_awaiting_confirmation",
        "trip_plan_ready",
        "trip_hike_active",
    }


def test_the_fake_responses_are_what_the_orchestrator_produces_now():
    """Rebuild them with: python -m orchestrator.api_view --write-examples"""
    for name, text in render_examples().items():
        assert (EXAMPLES / name).read_text() == text, f"{name} is out of date"
