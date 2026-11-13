# 005 — Each agent gets a scoped view, not the whole trip

**Owner:** Vidhatri · **Status:** accepted · **Code:** `orchestrator/views.py`

## Decision
Every agent that uses an LLM receives a small, fixed Pydantic "view" containing only the fields
its job needs. For example the Notifier sees the opening and the watch **nickname**; the Planner
sees fitness numbers and conditions but **no contacts**; the Reader sees only the email text.
A field that is not in the view can never reach a prompt.

`tests/vidhatri/test_views.py` fails if a forbidden field (contact, phone, email, coordinates) is
added to any view, or if the Notifier's field set changes.

## Measuring it
The runner records input tokens per agent; `UsageLog.to_markdown()` writes
`docs/context_tokens.md`. `views.estimate_tokens` gives a size estimate when no real call is made.

## Consequences
Less data in each prompt (cheaper, and less to leak), and the privacy promise is testable.
