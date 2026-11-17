"""Pytest setup for Sahana's tests (Planning and memory)."""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: needs a real external service (skip with -m 'not live')"
    )
