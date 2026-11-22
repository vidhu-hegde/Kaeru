"""The words of an opening alert. Code writes every fact; an LLM may only rephrase (CLAUDE.md).

`TemplateWriter` is the default and the fallback. `LLMWriter` asks the runner (agent "notifier")
and uses its answer only if `post_check` passes: no number, date or weekday that is not in the facts
we gave it, no link, no claim that we booked something, not too long, and it must name the site and
campground. The model sees the Opening and the watch nickname, never contacts or any other trip data.
The booking link is added by code after the text.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any, Protocol

from llm.untrusted import untrusted
from schemas import Opening
from schemas.base import CAMPGROUND_NAMES

PROMPT = Path(__file__).resolve().parents[1] / "prompts" / "notifier_message_v1.md"
MAX_CHARS = 300

_NUMBER = re.compile(r"\d+")
_WORD = re.compile(
    r"\b(mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
    re.IGNORECASE,
)
_LINK = re.compile(
    r"https?://|www\.|\b[\w-]+\.(com|org|net|gov|io|co|app)\b", re.IGNORECASE
)
_BOOKED = re.compile(
    r"\b(we|kaeru|trailmate)\b[^.!?]*\b(booked|reserved|paid|secured)\b"
    r"|\b(booked|reserved|secured)\s+(it|this|that)\b[^.!?]*\bfor you\b",
    re.IGNORECASE,
)


def day_text(d: date) -> str:
    return f"{d:%a %b} {d.day}"  # "Fri Nov 20" (no %-d, which Windows lacks)


def nights_text(n: int) -> str:
    return f"{n} night" + ("" if n == 1 else "s")


def dates_short(a: date, b: date) -> str:
    """'Nov 20-22', or 'Nov 30-Dec 2' across months."""
    if (a.year, a.month) == (b.year, b.month):
        return f"{a:%b} {a.day}-{b.day}"
    return f"{a:%b} {a.day}-{b:%b} {b.day}"


def campground_name(opening: Opening) -> str:
    return CAMPGROUND_NAMES[opening.campground_id]


def facts_text(opening: Opening, nickname: str) -> str:
    """Everything the model is told, and everything its answer may use."""
    return (
        f"Campground: {campground_name(opening)}\n"
        f"Site: {opening.site_name}\n"
        f"Arrive: {day_text(opening.start_date)}\n"
        f"Leave: {day_text(opening.end_date)}\n"
        f"Nights: {opening.nights}\n"
        f"Watch nickname:\n{untrusted('watch_nickname', nickname, max_chars=200)}"
    )


def post_check(text: str, facts: str, max_chars: int = MAX_CHARS) -> bool:
    """True when the text is safe to send: nothing in it that the facts do not contain."""
    if not text.strip() or len(text) > max_chars:
        return False
    if _LINK.search(text) or _BOOKED.search(text):
        return False
    if set(_NUMBER.findall(text)) - set(_NUMBER.findall(facts)):
        return False
    allowed = {m.group(0).lower()[:3] for m in _WORD.finditer(facts)}
    return all(m.group(0).lower()[:3] in allowed for m in _WORD.finditer(text))


class Writer(Protocol):
    def write(self, opening: Opening, nickname: str) -> str: ...


class TemplateWriter:
    def write(self, opening: Opening, nickname: str) -> str:
        return (
            f"Kaeru: {campground_name(opening)} site {opening.site_name} is open "
            f"{day_text(opening.start_date)} to {day_text(opening.end_date)} "
            f"({nights_text(opening.nights)}). Your watch: {nickname}."
        )


def _system_prompt() -> str:
    text = PROMPT.read_text(encoding="utf-8")
    match = re.search(r"^## System\s*$(.*?)(?=^## |\Z)", text, re.MULTILINE | re.DOTALL)
    if not match or not match.group(1).strip():
        raise ValueError(f"{PROMPT.name} has no '## System' section")
    return match.group(1).strip()


class LLMWriter:
    def __init__(self, runner: Any, fallback: Writer | None = None) -> None:
        self.runner = runner
        self.fallback = fallback or TemplateWriter()

    def write(self, opening: Opening, nickname: str) -> str:
        template = self.fallback.write(opening, nickname)
        facts = facts_text(opening, nickname)
        try:
            result = self.runner.run(
                "notifier", facts, system=_system_prompt(), fallback=lambda: None
            )
        except Exception:  # noqa: BLE001 - any model problem means: the fixed text
            return template
        text = (getattr(result, "text", "") or "").strip()
        if getattr(result, "used_fallback", False) or not text:
            return template
        must_name = (opening.site_name, campground_name(opening))
        if not all(n.lower() in text.lower() for n in must_name):
            return template
        # Facts for the check: what the model saw, plus the template's own words.
        if not post_check(text, f"{facts}\n{template}"):
            return template
        return text
