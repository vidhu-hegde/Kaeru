"""Checks AI-written text before it is used. If a check fails, the fixed template is used instead.

Project rules this enforces in code, not just in the prompt (CLAUDE.md):
  - Numbers come only from code and tools, never from an LLM: every number or time in the
    answer must already appear in the facts the model was given. Times are compared with
    their am/pm (12:00 am is not 12:00 pm), and number words ("twelve", "noon") count too.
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
# Rescue talk with no "contacted" verb ("The rangers know.", "Search and rescue is on the way.")
# is allowed only if the facts already say it (Francesca, #51).
_RESCUE = re.compile(
    r"\b(rescue\w*|rangers?|sheriff|police|on the way|on their way|help is coming|"
    r"help is on|search party|searching for|looking for them)\b",
    re.IGNORECASE,
)
_CONTACTED = r"(contacted|notified|informed|alerted|told|called|dispatched|reached)"
_CLAIMS_CONTACT = (
    # "Rescue was contacted", "rangers have been notified", "the park is informed".
    # A "not" in between breaks the match, so "TrailMate has not contacted anyone" is fine.
    re.compile(
        r"\b(has|have|had|was|were|is|are)\s+(already\s+)?(been\s+)?"
        + _CONTACTED
        + r"\b",
        re.IGNORECASE,
    ),
    # "We've notified the rangers", "we have called 911", "TrailMate alerted the park".
    re.compile(
        r"\b(we|i|trailmate|the app)(\s*['’]ve|\s+have|\s+has|\s+had)?\s+(already\s+)?"
        + _CONTACTED
        + r"\b",
        re.IGNORECASE,
    ),
)
# "3 pm", "3:05 p.m.", "12:00 am": written one way ("3:00 pm") so am/pm is compared too.
_AMPM = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*([ap])\.?\s?m\b\.?", re.IGNORECASE)
# 24-hour times like 14:00 or ISO 2027-07-15T14:00:00-07:00 (seconds allowed; the "-07:00"
# time-zone offset and the seconds themselves are not read as times).
_H24 = re.compile(
    r"(?<![\d:+-])([01]?\d|2[0-3]):([0-5]\d)(?::\d\d)?(?![\d:])(?!\s*[ap]\.?\s?m)",
    re.IGNORECASE,
)
# Spelled-out numbers bypass the digit check, so they must appear in the facts too. "one" is
# left out: "no one" and "one of the trails" are normal words, not amounts.
NUMBER_WORDS = frozenset(
    [
        "two",
        "three",
        "four",
        "five",
        "six",
        "seven",
        "eight",
        "nine",
        "ten",
        "eleven",
        "twelve",
        "thirteen",
        "fourteen",
        "fifteen",
        "sixteen",
        "seventeen",
        "eighteen",
        "nineteen",
        "twenty",
        "thirty",
        "forty",
        "fifty",
        "sixty",
        "seventy",
        "eighty",
        "ninety",
        "hundred",
        "thousand",
        "dozen",
        "half",
        "quarter",
        "noon",
        "midnight",
    ]
)
_WORD = re.compile(r"[a-z]+")


def numbers_in(text: str) -> set[str]:
    """Every number, time and date in the text, written one standard way (1,186 -> 1186)."""
    out = set()
    for token in _TOKEN.findall(text):
        token = token.replace(",", "").rstrip(".")
        if re.fullmatch(r"\d+\.0+", token):
            token = token.split(".")[0]
        out.add(token)
    return out


def times_in(text: str, with_24h: bool = False) -> set[str]:
    """Every clock time with am/pm, written "3:00 pm". `with_24h` also turns 14:00 into
    "2:00 pm" (for the facts, which may hold ISO times)."""
    out = {f"{int(h)}:{m or '00'} {ap.lower()}m" for h, m, ap in _AMPM.findall(text)}
    if with_24h:
        for h, m in _H24.findall(text):
            hour = int(h)
            out.add(f"{hour % 12 or 12}:{m} {'am' if hour < 12 else 'pm'}")
    return out


def number_words_in(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w in NUMBER_WORDS}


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
    if new := sorted(times_in(text) - times_in(facts, with_24h=True)):
        problems.append(f"times not in the facts: {', '.join(new)}")
    if new := sorted(number_words_in(text) - number_words_in(facts)):
        problems.append(f"number words not in the facts: {', '.join(new)}")
    if _LINK.search(text):
        problems.append("contains a link")
    if any(p.search(text) for p in _CLAIMS_CONTACT):
        problems.append("claims someone was contacted")
    allowed = {m.lower() for m in _RESCUE.findall(facts)}
    if new := sorted({m.lower() for m in _RESCUE.findall(text)} - allowed):
        problems.append(f"rescue words not in the facts: {', '.join(new)}")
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
