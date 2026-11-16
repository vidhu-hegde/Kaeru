"""Checks AI-written text before it is used. If a check fails, the fixed template is used instead.

Project rules this enforces in code, not just in the prompt (CLAUDE.md):
  - Numbers come only from code and tools, never from an LLM: every number or time in the
    answer must already appear in the facts the model was given.
  - The app never contacts rescue: the answer may not claim anyone was contacted or notified.
  - Links are built by code from IDs: the answer may not contain a link.

Used with the prompts in prompts/ (safety_explanation_v1, late_hiker_alert_v1, reviewer_check_v1).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path

PROMPTS = Path(__file__).resolve().parents[2] / "prompts"


@cache
def load_prompt(name: str) -> str:
    """The '## System' section of prompts/<name>.md: the system prompt sent to the model."""
    text = (PROMPTS / f"{name}.md").read_text(encoding="utf-8")
    match = re.search(r"^## System\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not match or not match.group(1).strip():
        raise ValueError(f"prompts/{name}.md has no '## System' section")
    return match.group(1).strip()


# Times like 3:00 or 12:05 (am/pm dropped), ISO dates, and numbers like 1,186 / 2.96 / 45.
_TOKEN = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|\d[\d,]*(?:\.\d+)?")
_LINK = re.compile(r"https?://|www\.", re.IGNORECASE)
_CLAIMS_CONTACT = (
    re.compile(
        r"\b(rescue|rangers?|police|911|the park|authorities|search and rescue)\b[^.!?]*"
        r"\b(has|have)\s+been\s+(contacted|notified|alerted|told|called)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(we|trailmate)\s+(have|has|'ve)\s+(contacted|notified|alerted|called|told)\b",
        re.IGNORECASE,
    ),
)


def numbers_in(text: str) -> set[str]:
    """Every number, time and date in the text, written one standard way (1,186 -> 1186)."""
    out = set()
    for token in _TOKEN.findall(text):
        token = token.replace(",", "").rstrip(".")
        if re.fullmatch(r"\d+\.0+", token):
            token = token.split(".")[0]
        out.add(token)
    return out


@dataclass(frozen=True)
class GuardResult:
    problems: tuple[str, ...] = field(default_factory=tuple)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_text(
    text: str,
    facts: str,
    *,
    max_chars: int,
    required: Iterable[str] = (),
) -> GuardResult:
    """Check model text against the facts it was given."""
    problems = []
    if not text.strip():
        problems.append("empty answer")
    if len(text) > max_chars:
        problems.append(f"too long: {len(text)} characters (limit {max_chars})")
    if new := sorted(numbers_in(text) - numbers_in(facts)):
        problems.append(f"numbers not in the facts: {', '.join(new)}")
    if _LINK.search(text):
        problems.append("contains a link")
    if any(p.search(text) for p in _CLAIMS_CONTACT):
        problems.append("claims someone was contacted")
    missing = [r for r in required if r.lower() not in text.lower()]
    if missing:
        problems.append(f"missing: {', '.join(missing)}")
    return GuardResult(tuple(problems))


def choose(
    model_text: str | None, template_text: str, guard: GuardResult | None
) -> str:
    """Use the model's text only if it passed every check; otherwise the template."""
    if model_text is None or guard is None or not guard.ok:
        return template_text
    return model_text


def parse_reviewer_problems(answer: str, plan_text: str) -> list[dict[str, str]] | None:
    """Read the Reviewer AI's JSON answer. None means 'ignore it' (bad format or made-up numbers).

    The AI can only add reasons to send a plan back; callers never use this to pass a plan.
    """
    try:
        data = json.loads(answer)
    except json.JSONDecodeError:
        return None
    problems = data.get("problems") if isinstance(data, dict) else None
    if not isinstance(problems, list):
        return None
    allowed = numbers_in(plan_text)
    clean = []
    for p in problems:
        if not (
            isinstance(p, dict)
            and isinstance(p.get("what"), str)
            and isinstance(p.get("where"), str)
            and p["what"].strip()
        ):
            return None
        if numbers_in(p["what"]) - allowed:
            return None
        clean.append({"what": p["what"].strip(), "where": p["where"].strip()})
    return clean
