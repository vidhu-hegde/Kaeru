"""The runnable demo is part of the deliverable: keep it working."""

from __future__ import annotations

from orchestrator import TripStatus
from orchestrator.demo import run


def test_demo_happy_path(capsys):
    orch = run()
    assert orch.get("t-1").status == TripStatus.COMPLETED
    assert "status path" in capsys.readouterr().out


def test_demo_storm_scenario_ends_with_an_approved_plan():
    orch = run(storm=True)
    assert orch.get("t-1").plan.revision == 2


def test_demo_loop_scenario_ends_with_an_escalation(capsys):
    orch = run(loop=True)
    assert orch.get("t-1").status == TripStatus.ESCALATED
    assert "review_exhausted" in capsys.readouterr().out
