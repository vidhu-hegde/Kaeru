"""Token and latency accounting for every LLM call (CLAUDE.md: context management).

The runner records one `UsageRecord` per run. `UsageLog.to_markdown()` is what produces
docs/context_tokens.md, the per-agent token report the proposal asks for.
"""

from __future__ import annotations

import threading
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(frozen=True)
class UsageRecord:
    trace_id: str
    agent: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    attempts: int
    outcome: str  # ok | fallback | tool_violation | failed
    at: datetime


@dataclass
class UsageLog:
    records: list[UsageRecord] = field(default_factory=list)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, rec: UsageRecord) -> None:
        with self._lock:
            self.records.append(rec)

    def by_agent(self) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = defaultdict(
            lambda: {
                "calls": 0,
                "input": 0,
                "output": 0,
                "latency": 0.0,
                "fallbacks": 0,
            }
        )
        for r in self.records:
            row = out[r.agent]
            row["calls"] += 1
            row["input"] += r.input_tokens
            row["output"] += r.output_tokens
            row["latency"] += r.latency_s
            row["fallbacks"] += r.outcome != "ok"
        return dict(out)

    def to_markdown(self) -> str:
        lines = [
            "# Context tokens per agent",
            "",
            "Measured by the LLM runner (`llm/runner.py`). Each agent sees only a scoped view of",
            "the trip (`orchestrator/views.py`), so these numbers are what that view costs.",
            "",
            "| Agent | Calls | Input tokens | Output tokens | Avg input / call | Fallbacks |",
            "|---|---|---|---|---|---|",
        ]
        for agent, row in sorted(self.by_agent().items()):
            avg = row["input"] / row["calls"] if row["calls"] else 0
            lines.append(
                f"| {agent} | {row['calls']:.0f} | {row['input']:.0f} | {row['output']:.0f} "
                f"| {avg:.0f} | {row['fallbacks']:.0f} |"
            )
        return "\n".join(lines) + "\n"

    def write_markdown(self, path: Path) -> None:
        path.write_text(self.to_markdown(), encoding="utf-8")
