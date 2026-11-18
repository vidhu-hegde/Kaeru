"""The AI-worded safety explanation, through the shared LLM runner (llm/).

The rules have already decided. The model only rewords the fixed explanation from explain.py,
and its answer is used only if it passes every code check in text_guard.py (numbers only from
the facts, no links, no "someone was contacted", short). Otherwise, or if the model can't be
reached, the fixed explanation is shown. A model answer can never change pass or flag.

Prompt: prompts/safety_explanation_v1.md. The model sees only the failed rule results: no names,
contacts or location (CLAUDE.md, context management).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from .checker import SafetyCheck
from .explain import _names, explain, readable
from .text_guard import check_text, choose, load_prompt

AGENT = "safety_explainer"  # llm/policy.py: Haiku, no tools
PROMPT = "safety_explanation_v1"
MAX_CHARS = 900  # about 120 words


class RunnerLike(Protocol):
    def run(self, agent: str, user: str, *, system: str, **kwargs: Any) -> Any: ...


def facts_text(check: SafetyCheck, names: Mapping[str, str] | None = None) -> str:
    """One line per failed rule with the numbers it recorded, written for people."""
    lines = []
    for r in check.failed:
        v = readable(r.values, _names(names))
        lines.append(f"- {r.rule_id}: " + ", ".join(f"{k} = {v[k]}" for k in sorted(v)))
    return "\n".join(lines)


def user_message(check: SafetyCheck, names: Mapping[str, str] | None = None) -> str:
    template = explain(check, names) or ""
    return (
        "Problems found by the safety rules:\n"
        f"{facts_text(check, names)}\n\n"
        "The same problems in plain words (our fixed text):\n"
        f"{template}"
    )


def explain_with_ai(
    check: SafetyCheck,
    runner: RunnerLike | None,
    names: Mapping[str, str] | None = None,
) -> str | None:
    """The AI wording when it passes every check, else the fixed explanation.

    None when the plan passed (nothing to explain). Never raises because of the model.
    """
    template = explain(check, names)
    if template is None or runner is None:
        return template
    user = user_message(check, names)
    try:
        result = runner.run(
            AGENT, user, system=load_prompt(PROMPT), fallback=lambda: None
        )
    except Exception:  # noqa: BLE001 - any model problem means: show the fixed text
        return template
    if result.used_fallback or not result.text:
        return template
    text = result.text.strip()
    return choose(text, template, check_text(text, user, max_chars=MAX_CHARS))
