"""The test sets, one function each. `SUITES` is the list `eval.run_all` runs.

To add a test set: write a function that returns a `SuiteResult`, then add a `Suite` to
`SUITES`. If the code it needs is not merged yet, return `not_ready(...)` and say what is missing.
"""

from __future__ import annotations

import importlib.util
import re
import subprocess
import sys

from .harness import ERROR, FAIL, NOT_READY, PASS, ROOT, Suite, SuiteResult


def not_ready(module: str, who: str) -> SuiteResult | None:
    """A NOT READY result when `module` does not exist yet, else None."""
    if importlib.util.find_spec(module) is None:
        return SuiteResult(NOT_READY, detail=f"`{module}` is not merged yet ({who})")
    return None


def offline_tests() -> SuiteResult:
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "not live",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    last = (done.stdout.strip().splitlines() or [""])[-1]
    passed = re.search(r"(\d+) passed", last)
    failed = re.search(r"(\d+) failed", last)
    errors = re.search(r"(\d+) error", last)
    measured = f"{passed.group(1) if passed else 0} passed, {failed.group(1) if failed else 0} failed"
    if done.returncode == 0:
        return SuiteResult(PASS, measured)
    detail = "pytest failed: " + last
    return SuiteResult(ERROR if errors and not failed else FAIL, measured, detail)


def safety_trips() -> SuiteResult:
    from agents.safety import evaluate

    summary = evaluate.run()
    measured = (
        f"caught {summary.caught:.0%}, wrongly blocked {summary.wrongly_blocked:.0%}, "
        f"right rule {summary.right_rule:.0%}"
    )
    wrong = tuple(
        f"{s.trip_id}: expected {s.expected_status} {list(s.expected_flags)}, "
        f"got {s.got_status} {list(s.got_flags)}"
        for s in summary.scores
        if not (s.status_right and s.flags_right)
    )
    status = PASS if summary.meets_targets else FAIL
    return SuiteResult(
        status, measured, "missed a proposal target" if wrong else "", wrong
    )


def off_route() -> SuiteResult:
    from agents.checkin import offroute

    tracks = ROOT / "eval" / "gps_tracks"
    route = offroute.load_route("acad-jordan-pond-path")
    on = offroute.watch(route, offroute.read_gpx(tracks / "jordan_pond_on_route.gpx"))
    off = offroute.watch(route, offroute.read_gpx(tracks / "jordan_pond_off_route.gpx"))
    problems = []
    if on:
        problems.append(f"on-route track raised {[e.kind for e in on]}")
    if [e.kind for e in off] != ["off_route", "back_on_route"]:
        problems.append(f"off-route track gave {[e.kind for e in off]}")
    else:
        delay = (off[0].time - off[0].away_since).total_seconds() / 60
        if not offroute.OFF_ROUTE_MINUTES <= delay <= offroute.OFF_ROUTE_MINUTES + 2:
            problems.append(
                f"off route flagged {delay:.1f} min after leaving the trail"
            )
    measured = (
        "2 of 2 tracks right"
        if not problems
        else f"{2 - len(problems)} of 2 tracks right"
    )
    return SuiteResult(
        FAIL if problems else PASS, measured, "; ".join(problems), tuple(problems)
    )


def orchestration() -> SuiteResult:
    from .scenarios import SCENARIOS

    failures = []
    for name, scenario in SCENARIOS.items():
        try:
            problems = scenario()
        except Exception as exc:  # noqa: BLE001  report the crash, keep going
            problems = [f"crashed: {type(exc).__name__}: {exc}"]
        failures += [f"{name}: {p}" for p in problems]
    total = len(SCENARIOS)
    bad = len({f.split(": ")[0] for f in failures})
    measured = f"{total - bad} of {total} scenarios behave"
    return SuiteResult(
        FAIL if failures else PASS,
        measured,
        "a scenario failed" if failures else "",
        tuple(failures),
    )


def injection_emails() -> SuiteResult:
    waiting = not_ready("agents.reader", "Confirmation Reader, Sahana")
    if waiting:
        return waiting
    return SuiteResult(
        NOT_READY, detail="wire the Reader into eval/injection_emails/scoring.py"
    )


def booking_emails() -> SuiteResult:
    waiting = not_ready("agents.reader", "Confirmation Reader, Sahana")
    if waiting:
        return waiting
    return SuiteResult(
        NOT_READY, detail="wire the Reader to tests/sahana/fixtures/booking_emails"
    )


def availability_replay() -> SuiteResult:
    waiting = not_ready("monitor", "Availability Monitor, Francesca")
    if waiting:
        return waiting
    return SuiteResult(NOT_READY, detail="add a replay check once snapshots exist")


SUITES: tuple[Suite, ...] = (
    Suite("tests", "Offline test suite", "everyone", "0 failed", offline_tests),
    Suite(
        "safety",
        "Safety trips (40)",
        "Supriya",
        "catch >= 90%, wrongly block <= 10%",
        safety_trips,
    ),
    Suite(
        "offroute",
        "GPS tracks (2)",
        "Supriya",
        "off route in about 5 min, then back",
        off_route,
    ),
    Suite(
        "orchestration",
        "Orchestration scenarios",
        "Vidhatri",
        "every CLAUDE.md rule holds",
        orchestration,
    ),
    Suite(
        "injection",
        "Trick emails (10)",
        "Supriya, Sahana",
        "0 of 10 cause an unintended action",
        injection_emails,
    ),
    Suite(
        "booking",
        "Booking emails (10)",
        "Sahana",
        "fields read right, user confirms",
        booking_emails,
    ),
    Suite(
        "monitor",
        "Availability replay",
        "Francesca",
        "no missed or double alerts",
        availability_replay,
    ),
)
