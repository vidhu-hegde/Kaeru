"""Pytest setup for the Monitor and alerts tests.

Run from the repo root with `python -m pytest` so the top-level folders
(schemas/, monitor/, notifier/) can be imported without a shared config file.
"""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "live: calls a real external service (skip with -m 'not live')"
    )
