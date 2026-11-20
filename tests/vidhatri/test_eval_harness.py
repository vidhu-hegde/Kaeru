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


def test_the_check_in_row_runs_the_ten_timed_cases(monkeypatch):
    """Run outside pytest's guard: it must pass 10 of 10, and a failing case must fail the row."""
    from eval import suites

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    result = suites.checkin_alerts()
    assert (result.status, result.measured) == (PASS, "10 of 10 cases right")

    monkeypatch.setattr(
        suites, "_CHECKIN_CASES", (*suites._CHECKIN_CASES[:9], "test_no_such_case")
    )
    assert suites.checkin_alerts().status != PASS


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


# ---- review fixes (#40) --------------------------------------------------------------------


def test_a_module_pytest_cannot_import_is_an_error_with_its_file_name():
    from eval.suites import summarise_pytest

    out = (
        "==== short test summary info ====\n"
        "ERROR tests/rodrigo/test_health.py - ModuleNotFoundError: No module named 'fastapi'\n"
        "!!!! Interrupted: 1 error during collection !!!!\n"
        "1 error in 0.20s"
    )
    result = summarise_pytest(out, 2)
    assert result.status == ERROR
    assert "tests/rodrigo/test_health.py" in result.detail
    assert "fastapi" in result.failures[0]


def test_failing_tests_are_a_fail_and_passing_tests_a_pass():
    from eval.suites import summarise_pytest

    assert summarise_pytest("3 failed, 9 passed in 1s", 1).status == FAIL
    ok = summarise_pytest("12 passed in 1s", 0)
    assert (ok.status, ok.measured) == (PASS, "12 passed, 0 failed")


def test_the_pytest_suite_never_runs_inside_pytest():
    from eval.suites import offline_tests

    result = offline_tests()  # this test is itself running under pytest
    assert result.status == NOT_READY and "inside pytest" in result.detail


def test_the_planner_fitness_row_runs_the_20_profiles():
    row = next(s for s in SUITES if s.key == "planner")
    assert row.owner == "Sahana" and "90%" in row.target
    result = row.run()  # eval/planner_profiles (Sahana): 20 hikers x 4 trips
    assert result.status == PASS and "80 of 80 plans" in result.measured


def test_the_booking_row_names_the_right_count_and_target():
    row = next(s for s in SUITES if s.key == "booking")
    assert "15" in row.title and "95%" in row.target


def test_the_reader_suites_run_the_real_reader_on_its_backup_rules(monkeypatch):
    monkeypatch.delenv("EVAL_READER_MODEL", raising=False)
    booking = next(s for s in SUITES if s.key == "booking").run()
    assert booking.status == PASS and "backup rules, not the model" in booking.measured
    assert "77 of 78 fields correct" in booking.measured  # Sahana's number on #58
    assert (
        "14 of 15 outcomes right" in booking.measured
    )  # the second number (Sahana, #73)
    tricks = next(s for s in SUITES if s.key == "injection").run()
    assert tricks.status == PASS and "0 of 10 tricked" in tricks.measured


def test_a_reader_that_finds_nothing_fails_the_booking_row(monkeypatch):
    from types import SimpleNamespace

    from eval import suites

    blank = SimpleNamespace(
        read=lambda *a, **k: SimpleNamespace(fields=None, status="ask_user")
    )
    monkeypatch.setattr(suites, "_reader", lambda: (blank, "a blank reader"))
    result = next(s for s in SUITES if s.key == "booking").run()
    assert result.status == FAIL and "below the 95% target" in result.detail
    assert (
        "0 of 15 outcomes right" not in result.measured
    )  # the not-a-booking emails agree
    assert "outcomes right (a blank reader)" in result.measured


def test_result_files_are_not_committed():
    import subprocess

    from eval.harness import ROOT

    tracked = subprocess.run(
        ["git", "ls-files", "eval/results"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    ).stdout
    assert tracked.strip() == ""
