"""Fixtures for the orchestration tests. Run from the repo root: python -m pytest."""

from __future__ import annotations

import pytest

from orchestrator import Orchestrator, fakes, make_stub_agents


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "live: calls a real external service")


@pytest.fixture
def make():
    """Build an Orchestrator on stub agents. Keyword arguments replace individual stubs."""

    def build(**overrides):
        agents = make_stub_agents(**overrides)
        return Orchestrator(agents, clock=lambda: fakes.NOW), agents

    return build
