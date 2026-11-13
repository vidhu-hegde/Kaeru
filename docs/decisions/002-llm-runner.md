# 002 — One LLM runner; code-only agents cannot call a model

**Owner:** Vidhatri · **Status:** accepted · **Code:** `llm/`

## Context
Six agents use an LLM. Without one shared wrapper each would invent its own retries, logging
and tool handling, and the token numbers the report needs would be scattered.

## Decision
Every LLM call goes through `llm.LLMRunner`. It provides, per agent policy (`llm/policy.py`):
model and token limit, **an enforced tool allow-list**, timeout, retry with backoff for transient
errors only, an optional deterministic **fallback**, structured output validated against a Pydantic
model (one repair try), per-call token and latency records, and a JSON trace line.

- Only `AnthropicClient` imports the SDK. Tests use `FakeClient`, so the offline suite makes no
  network call.
- Code-only agents (Orchestrator, Availability Monitor, Conditions) have **no policy**; asking the
  runner to call a model for them raises `NoPolicy`.
- Agents that read untrusted text (Reader, Notifier, Intake, Safety explainer, Reviewer) have an
  **empty tool allow-list**. A model tricked by a hidden instruction has nothing to call, and a
  call it makes anyway is refused (`ToolNotAllowed`).
- Untrusted text is wrapped by `llm.untrusted()`; a closing tag inside it cannot escape the block.

## Consequences
A fallback means an LLM outage never blocks an alert (the Notifier falls back to a fixed
template). `UsageLog.to_markdown()` produces `docs/context_tokens.md`. LangSmith can be added as
another `Tracer` without touching callers.
