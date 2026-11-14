"""The testing harness: one table, honest statuses, and an exit code that means something."""

from __future__ import annotations

import json

import pytest

from eval import harness
from eval.harness import ERROR, FAIL, NOT_READY, PASS, Suite, SuiteResult
from eval.run_all import main
from eval.scenarios import SCENARIOS
from eval.suites import SUITES


def _suite(key: str, result: SuiteResult | Exception) -> Suite:
    def run() -> SuiteResult:
        if isinstance(result, Exception):
            raise result
        return result

    return Suite(key, f"Suite {key}", "someone", "a target", run)


def test_a_crashing_suite_is_an_error_and_does_not_hide_the_others():
    rows = harness.run_suites(
        [
            _suite("a", SuiteResult(PASS, "all good")),
            _suite("b", RuntimeError("boom")),
            _suite("c", SuiteResult(PASS, "fine")),
        ]
    )
    assert [r.result.status for r in rows] == [PASS, ERROR, PASS]
    assert "boom" in rows[1].result.detail
    assert harness.exit_code(rows) == 1


def test_exit_codes():
    ok = harness.run_suites([_suite("a", SuiteResult(PASS, "x"))])
    waiting = harness.run_suites([_suite("a", SuiteResult(NOT_READY, detail="later"))])
    failed = harness.run_suites([_suite("a", SuiteResult(FAIL, "x", "missed"))])
    assert harness.exit_code(ok) == 0
    assert harness.exit_code(waiting) == 0  # shown, not failed...
    assert harness.exit_code(waiting, strict=True) == 1  # ...unless we ask for strict
    assert harness.exit_code(failed) == 1


def test_the_table_shows_every_suite_and_why_one_failed_or_waits():
    rows = harness.run_suites(
        [
            _suite("a", SuiteResult(PASS, "100%")),
            _suite("b", SuiteResult(FAIL, "50%", "missed it", ("U03: wrong",))),
            _suite("c", SuiteResult(NOT_READY, detail="`monitor` is not merged yet")),
        ]
    )
    table = harness.render_table(rows)
    for title in ("Suite a", "Suite b", "Suite c"):
        assert title in table
    assert "U03: wrong" in table
    assert "not merged yet" in table
    assert "1 pass  1 fail  1 not ready  0 error" in table


def test_results_are_written_as_markdown_and_json(tmp_path):
    rows = harness.run_suites([_suite("a", SuiteResult(PASS, "100%"))])
    path = harness.write_results(rows, harness.utcnow(), tmp_path)
    assert path.name == "latest.json"
    assert json.loads(path.read_text())["suites"][0]["status"] == PASS
    assert "| Suite a |" in (tmp_path / "latest.md").read_text()


def test_every_suite_has_an_owner_a_target_and_a_unique_key():
    assert len({s.key for s in SUITES}) == len(SUITES)
    assert all(s.owner and s.target and s.title for s in SUITES)


def test_the_cli_runs_chosen_suites_without_writing(capsys):
    code = main(["--only", "safety", "orchestration", "--no-write"])
    out = capsys.readouterr().out
    assert code == 0
    assert "Safety trips" in out and "Orchestration scenarios" in out
    assert "Offline test suite" not in out


def test_the_cli_rejects_an_unknown_suite():
    with pytest.raises(SystemExit):
        main(["--only", "nope"])


# ---- the orchestration scenarios -----------------------------------------------------------


@pytest.mark.parametrize("name", list(SCENARIOS))
def test_each_scenario_passes_on_the_real_orchestrator(name):
    assert SCENARIOS[name]() == []


def test_a_scenario_fails_when_the_rule_it_checks_is_broken(monkeypatch):
    """The scenarios must be able to fail: forget which events were applied."""
    from orchestrator import service

    monkeypatch.setattr(service.EventLog, "__contains__", lambda self, event_id: False)
    monkeypatch.setattr(service.EventLog, "append", lambda self, event: True)
    problems = SCENARIOS["the same opening never alerts twice"]()
    assert problems, "breaking the dedupe did not fail the scenario"
