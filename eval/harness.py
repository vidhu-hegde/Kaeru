"""The testing harness: run every test set, print one results table.

A suite is a function that returns a `SuiteResult`. `run_suites` runs each one, never lets one
broken suite hide the others, and `render_table` prints the table for the report.

Four outcomes, and a suite that cannot run yet is never hidden:
    PASS       met its proposal target
    FAIL       ran and missed the target (the harness exits with 1)
    NOT READY  the code it tests is not merged yet (shown, not counted as a pass; `--strict` fails)
    ERROR      the suite itself crashed (the harness exits with 1)
"""

from __future__ import annotations

import json
import time
import traceback
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

PASS, FAIL, NOT_READY, ERROR = "PASS", "FAIL", "NOT READY", "ERROR"
ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = ROOT / "eval" / "results"


@dataclass(frozen=True)
class SuiteResult:
    status: str
    measured: str = ""  # what we got, for example "caught 100%, wrongly blocked 0%"
    detail: str = ""  # one line on why (for FAIL, ERROR and NOT READY)
    failures: tuple[str, ...] = ()  # the individual cases that failed


@dataclass(frozen=True)
class Suite:
    key: str
    title: str
    owner: str
    target: str  # the proposal target, in words
    run: Callable[[], SuiteResult]


@dataclass(frozen=True)
class Row:
    key: str
    title: str
    owner: str
    target: str
    result: SuiteResult
    seconds: float = field(default=0.0)


def run_suites(suites: Sequence[Suite]) -> list[Row]:
    rows = []
    for suite in suites:
        started = time.perf_counter()
        try:
            result = suite.run()
        except Exception as exc:  # noqa: BLE001  one broken suite must not hide the others
            result = SuiteResult(
                ERROR,
                detail=f"{type(exc).__name__}: {exc}",
                failures=(traceback.format_exc().strip().splitlines()[-1],),
            )
        rows.append(
            Row(
                suite.key,
                suite.title,
                suite.owner,
                suite.target,
                result,
                time.perf_counter() - started,
            )
        )
    return rows


def exit_code(rows: Sequence[Row], strict: bool = False) -> int:
    bad = {FAIL, ERROR} | ({NOT_READY} if strict else set())
    return 1 if any(r.result.status in bad for r in rows) else 0


def _cell(text: str, width: int) -> str:
    return text if len(text) <= width else text[: width - 1] + "…"


def render_table(rows: Sequence[Row]) -> str:
    headers = ("Test set", "Owner", "Target", "Result", "Status")
    widths = (30, 12, 42, 52, 9)
    body = [
        (
            r.title,
            r.owner,
            r.target,
            r.result.measured or r.result.detail,
            r.result.status,
        )
        for r in rows
    ]
    line = "  ".join(f"{h:<{w}}" for h, w in zip(headers, widths, strict=True))
    out = [line, "  ".join("-" * w for w in widths)]
    for row in body:
        out.append(
            "  ".join(f"{_cell(c, w):<{w}}" for c, w in zip(row, widths, strict=True))
        )
    counts = {
        s: sum(r.result.status == s for r in rows)
        for s in (PASS, FAIL, NOT_READY, ERROR)
    }
    out += ["", "  ".join(f"{n} {s.lower()}" for s, n in counts.items())]
    for r in rows:
        if r.result.status in (FAIL, ERROR):
            out.append(f"\n{r.title}: {r.result.detail}")
            out += [f"  - {f}" for f in r.result.failures]
        elif r.result.status == NOT_READY:
            out.append(f"\n{r.title} is not ready: {r.result.detail}")
    return "\n".join(out)


def render_markdown(rows: Sequence[Row], ran_at: datetime) -> str:
    lines = [
        "# Test results",
        "",
        (
            f"Made by `python -m eval.run_all` on {ran_at:%Y-%m-%d %H:%M} UTC. "
            "Do not edit by hand."
        ),
        "",
        "| Test set | Owner | Target | Result | Status |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        text = (r.result.measured or r.result.detail).replace("|", "/")
        lines.append(
            f"| {r.title} | {r.owner} | {r.target} | {text} | {r.result.status} |"
        )
    return "\n".join(lines) + "\n"


def write_results(
    rows: Sequence[Row], ran_at: datetime, directory: Path = RESULTS_DIR
) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "latest.md").write_text(
        render_markdown(rows, ran_at), encoding="utf-8"
    )
    data = {
        "ran_at": ran_at.isoformat(),
        "suites": [
            {
                **{k: v for k, v in asdict(r).items() if k != "result"},
                **asdict(r.result),
            }
            for r in rows
        ],
    }
    path = directory / "latest.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def utcnow() -> datetime:
    return datetime.now(UTC)
