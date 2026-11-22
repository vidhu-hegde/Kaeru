"""The replay check behind the "Availability replay" row of `python -m eval.run_all`:
every made-up cancellation on the real saved answers is alerted exactly once, and nothing else is."""

from __future__ import annotations

import pytest

from monitor import replay_check
from monitor.monitor import Monitor
from monitor.replay_check import run


def test_every_cancellation_on_the_real_answers_alerts_exactly_once() -> None:
    result = run(cases=20)
    assert result.cases == 20
    assert result.alerted_once == 20
    assert result.missed == [] and result.doubled == [] and result.false_alarms == []
    assert result.passed
    assert "20 of 20" in result.summary() and "synthetic" in result.summary()


def test_a_monitor_that_reports_twice_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Twice(Monitor):
        def poll(self, watches, now):
            found = super().poll(watches, now)
            return found + found  # every opening twice

    monkeypatch.setattr(replay_check, "Monitor", Twice)
    result = run(cases=3)
    assert not result.passed and len(result.doubled) == 3


def test_a_monitor_that_finds_nothing_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Blind(Monitor):
        def poll(self, watches, now):
            super().poll(watches, now)
            return []

    monkeypatch.setattr(replay_check, "Monitor", Blind)
    result = run(cases=3)
    assert not result.passed and len(result.missed) == 3


def test_a_monitor_that_alerts_on_the_first_look_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Eager(Monitor):
        def __init__(self, *a, **k) -> None:
            super().__init__(*a, **k)
            self.report_existing = (
                True  # reports what is already free on the first poll
            )

    monkeypatch.setattr(replay_check, "Monitor", Eager)
    result = run(cases=3)
    assert not result.passed and result.false_alarms


def test_it_refuses_to_run_with_no_saved_answers(tmp_path) -> None:
    with pytest.raises(ValueError, match="no saved"):
        run(folder=tmp_path)
