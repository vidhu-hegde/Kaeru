"""The trip state machine and the routing table."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from orchestrator import (
    ROUTES,
    TRANSITIONS,
    AgentName,
    InvalidTransition,
    TripStatus,
    next_agent,
)
from orchestrator.routing import README_END, README_START, render_table, update_readme
from orchestrator.status import (
    TERMINAL,
    assert_transition,
    can_transition,
    reachable_from,
)

ROOT = Path(__file__).resolve().parents[2]


def test_every_status_has_transitions_and_a_route():
    assert set(TRANSITIONS) == set(TripStatus)
    assert set(ROUTES) == set(TripStatus)


def test_no_dead_states_everything_is_reachable_from_intake():
    assert reachable_from(TripStatus.INTAKE) == set(TripStatus)


def test_terminal_states_go_nowhere_and_everything_else_can_end():
    for status in TERMINAL:
        assert TRANSITIONS[status] == frozenset()
    # every non-terminal status can eventually reach a terminal one (no trap states)
    for status in set(TripStatus) - TERMINAL:
        assert reachable_from(status) & TERMINAL, status


def test_transitions_only_point_at_real_statuses():
    for targets in TRANSITIONS.values():
        assert targets <= set(TripStatus)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (TripStatus.INTAKE, TripStatus.PLANNING),  # cannot skip confirmation
        (
            TripStatus.AWAITING_CONFIRMATION,
            TripStatus.PLANNING,
        ),  # must go via confirmed
        (TripStatus.WATCHING, TripStatus.PLAN_READY),
        (TripStatus.PLANNING, TripStatus.PLAN_READY),  # must pass safety and review
        (TripStatus.SAFETY_CHECK, TripStatus.PLAN_READY),  # must pass the Reviewer
        (TripStatus.COMPLETED, TripStatus.PLANNING),
        (TripStatus.CANCELLED, TripStatus.WATCHING),
    ],
)
def test_shortcuts_are_refused(old, new):
    assert not can_transition(old, new)
    with pytest.raises(InvalidTransition):
        assert_transition(old, new)


def test_a_plan_reaches_plan_ready_only_through_review():
    """The only way into plan_ready from the planning pipeline is review (or a finished hike)."""
    into_ready = {
        s for s, targets in TRANSITIONS.items() if TripStatus.PLAN_READY in targets
    }
    assert into_ready == {
        TripStatus.REVIEW,
        TripStatus.HIKE_ACTIVE,
        TripStatus.OVERDUE,
        TripStatus.ESCALATED,  # the user resumes an already approved plan
    }


def test_planning_can_only_start_from_confirmed_or_a_loop_back():
    into_planning = {
        s for s, targets in TRANSITIONS.items() if TripStatus.PLANNING in targets
    }
    assert TripStatus.AWAITING_CONFIRMATION not in into_planning
    assert TripStatus.CONFIRMED in into_planning


def test_the_ten_agents_and_the_routes_that_use_them():
    assert len(AgentName) == 10
    used = {r.agent for r in ROUTES.values() if r.agent}
    # every agent except the Orchestrator itself is routed to from some status
    assert used == set(AgentName) - {AgentName.ORCHESTRATOR}


def test_routing_modes_make_sense():
    for status, route in ROUTES.items():
        assert route.status == status
        if route.mode in ("wait", "human", "end"):
            assert route.agent is None, status
        else:
            assert route.agent is not None, status
    assert next_agent(TripStatus.OPENING_FOUND) == AgentName.NOTIFIER
    assert next_agent(TripStatus.REVIEW) == AgentName.REVIEWER
    assert ROUTES[TripStatus.AWAITING_CONFIRMATION].mode == "human"


def test_table_lists_every_status():
    table = render_table()
    for status in TripStatus:
        assert f"`{status.value}`" in table


def test_readme_routing_section_matches_the_code():
    """If this fails run: python -m orchestrator --write-readme"""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(
        re.escape(README_START) + r"\n(.*?)\n" + re.escape(README_END), text, re.DOTALL
    )
    assert match, "README.md has no routing-table markers"
    assert match.group(1) == render_table()


def test_update_readme_is_idempotent(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text(f"# x\n{README_START}\nold\n{README_END}\n", encoding="utf-8")
    assert update_readme(readme) is True
    assert update_readme(readme) is False
    assert render_table() in readme.read_text(encoding="utf-8")


def test_update_readme_needs_markers(tmp_path):
    readme = tmp_path / "README.md"
    readme.write_text("# nothing here\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        update_readme(readme)
