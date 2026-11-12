"""Runs the Safety Checker on the 40 test trips and checks the proposal targets.

Skipped until data/clean/trails.csv (Hussain's PR #7 and #8) is on the branch. Locally:
    python -m agents.safety.evaluate --trails <path to trails.csv>
"""

from __future__ import annotations

import pytest

from agents.safety.evaluate import report, run
from agents.safety.trails import TRAILS_CSV

pytestmark = pytest.mark.skipif(
    not TRAILS_CSV.exists(),
    reason="data/clean/trails.csv not on this branch yet (PR #7, #8)",
)


def test_meets_proposal_targets() -> None:
    summary = run()
    assert summary.meets_targets, report(summary)


def test_every_trip_flags_exactly_the_expected_rules() -> None:
    summary = run()
    wrong = [
        s.trip_id for s in summary.scores if not (s.status_right and s.flags_right)
    ]
    assert not wrong, report(summary)
