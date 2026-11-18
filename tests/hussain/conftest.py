"""Shared setup for Hussain's tests (Workstream 2: Data and tools).

The data scripts live in scripts/ and import each other as plain modules (`from common import ...`),
so that folder is put on the import path here.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def pytest_configure(config) -> None:
    config.addinivalue_line(
        "markers", "live: calls a real external service (skip with -m 'not live')"
    )
