"""The ONE place the app calls an LLM (CLAUDE.md: all LLM calls go through one runner).

For every call the runner gives you: the agent's model and token limit, an enforced tool
allow-list, a timeout, retry with backoff for transient errors, an optional deterministic
fallback, structured output validated against a Pydantic model, token counts and a trace line.

What it does NOT do: decide anything. Pass/flag, numbers and routing stay in code.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, ValidationError

from .client import (
    LLMClient,
    LLMResponse,
    PermanentLLMError,
    ToolCall,
    ToolSpec,
    TransientLLMError,
)
from .policy import POLICIES, STRUCTURED_OUTPUT_TOOL, AgentPolicy
from .untrusted import STANDING_RULES
from .usage import UsageLog, UsageRecord

T = TypeVar("T", bound=BaseModel)
log = logging.getLogger("trailmate.llm")


class ToolNotAllowed(RuntimeError):
    """The agent asked for (or the model called) a tool that is not on its allow-list."""


class LLMUnavailable(RuntimeError):
    """The call failed after every retry and no fallback was given."""


class NoPolicy(ValueError):
    """The agent has no LLM policy: code-only agents may not call the LLM."""


class Tracer(Protocol):
    def emit(self, event: Mapping[str, Any]) -> None: ...


class LoggingTracer:
    """Writes one structured JSON line per run to the `trailmate.llm` logger."""

    def emit(self, event: Mapping[str, Any]) -> None:
        log.info(json.dumps(dict(event), default=str, sort_keys=True))


@dataclass(frozen=True)
class RunResult:
    text: str
    parsed: BaseModel | None
    tool_calls: tuple[ToolCall, ...]
    used_fallback: bool
    attempts: int
    input_tokens: int
    output_tokens: int
    trace_id: str
    error: str | None = None
    fallback_value: Any = None

    @property
    def ok(self) -> bool:
        return not self.used_fallback and self.error is None


def _structured_tool(model: type[BaseModel]) -> ToolSpec:
    return ToolSpec(
        STRUCTURED_OUTPUT_TOOL,
        "Return your final answer by calling this tool exactly once.",
        model.model_json_schema(),
    )


class LLMRunner:
    def __init__(
        self,
        client: LLMClient,
        *,
        policies: Mapping[str, AgentPolicy] | None = None,
        usage: UsageLog | None = None,
        tracer: Tracer | None = None,
        sleep: Callable[[float], None] = time.sleep,
        backoff_s: float = 0.5,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.client = client
        self.policies = dict(POLICIES if policies is None else policies)
        self.usage = usage if usage is not None else UsageLog()
        self.tracer: Tracer = tracer or LoggingTracer()
        self._sleep = sleep
        self._backoff_s = backoff_s
        self._clock = clock

    # ------------------------------------------------------------------------------------
    def run(
        self,
        agent: str,
        user: str,
        *,
        system: str,
        tools: Sequence[ToolSpec] = (),
        schema: type[T] | None = None,
        fallback: Callable[[], Any] | None = None,
        trace_id: str | None = None,
    ) -> RunResult:
        """Call the model for `agent`. `schema` asks for structured output (validated);
        `fallback` is a deterministic function used if the model cannot be reached or its
        answer is unusable. Raises `ToolNotAllowed` or `LLMUnavailable` only with no fallback."""
        policy = self.policies.get(agent)
        if policy is None:
            raise NoPolicy(
                f"{agent!r} has no LLM policy; code-only agents may not call the LLM"
            )
        trace_id = trace_id or uuid.uuid4().hex[:12]
        self._check_requested_tools(policy, tools)

        all_tools = tuple(tools)
        if schema is not None:
            all_tools += (_structured_tool(schema),)
        messages = ({"role": "user", "content": user},)
        started = time.monotonic()
        in_tok = out_tok = attempts = 0
        error: str | None = None
        response: LLMResponse | None = None
        parsed: BaseModel | None = None
        violation = False

        repaired = False
        while attempts <= policy.retries + 1:
            attempts += 1
            try:
                response = self.client.complete(
                    self._request(policy, system, messages, all_tools, schema)
                )
            except TransientLLMError as err:
                error = f"transient: {err}"
                if attempts > policy.retries:
                    break
                self._sleep(self._backoff_s * 2 ** (attempts - 1))
                continue
            except PermanentLLMError as err:
                error = f"permanent: {err}"
                break
            in_tok += response.input_tokens
            out_tok += response.output_tokens
            error = None

            bad = [
                c.name
                for c in response.tool_calls
                if not self._allowed(policy, c.name, schema is not None)
            ]
            if bad:
                violation = True
                error = f"model called tools not on the allow-list: {bad}"
                log.warning("tool allow-list violation by %s: %s", agent, bad)
                break
            if schema is None:
                break
            parsed, parse_error = self._parse(schema, response)
            if parsed is not None:
                break
            error = f"unusable structured answer: {parse_error}"
            if repaired:
                break
            repaired = True  # one repair try, then give up
            messages = messages + (
                {"role": "assistant", "content": response.text or "(tool call)"},
                {
                    "role": "user",
                    "content": f"Your answer was not valid ({parse_error}). "
                    f"Call {STRUCTURED_OUTPUT_TOOL} again with a valid answer.",
                },
            )

        used_fallback = False
        fallback_value: Any = None
        if error is not None:
            if fallback is None:
                self._record(
                    policy, trace_id, in_tok, out_tok, started, attempts, "failed"
                )
                if violation:
                    raise ToolNotAllowed(error)
                raise LLMUnavailable(error)
            used_fallback = True
            fallback_value = fallback()
        outcome = (
            "ok" if error is None else ("tool_violation" if violation else "fallback")
        )
        self._record(policy, trace_id, in_tok, out_tok, started, attempts, outcome)
        return RunResult(
            text=response.text if response and error is None else "",
            parsed=parsed if error is None else None,
            tool_calls=response.tool_calls if response and error is None else (),
            used_fallback=used_fallback,
            attempts=attempts,
            input_tokens=in_tok,
            output_tokens=out_tok,
            trace_id=trace_id,
            error=error,
            fallback_value=fallback_value,
        )

    # ------------------------------------------------------------------------------------
    @staticmethod
    def _allowed(policy: AgentPolicy, name: str, structured: bool) -> bool:
        # The result tool is only allowed when we asked for structured output: a model that
        # calls a tool we never offered is misbehaving, whatever the tool is called.
        if name == STRUCTURED_OUTPUT_TOOL:
            return structured
        return name in policy.allowed_tools

    def _check_requested_tools(
        self, policy: AgentPolicy, tools: Sequence[ToolSpec]
    ) -> None:
        extra = [t.name for t in tools if t.name not in policy.allowed_tools]
        if extra:
            raise ToolNotAllowed(f"{policy.agent} may not use tools {extra}")

    @staticmethod
    def _request(
        policy: AgentPolicy,
        system: str,
        messages: tuple[Mapping[str, Any], ...],
        tools: tuple[ToolSpec, ...],
        schema: type[BaseModel] | None,
    ):
        from .client import LLMRequest

        return LLMRequest(
            system=f"{system}\n\n{STANDING_RULES}",
            messages=messages,
            model=policy.model,
            max_tokens=policy.max_tokens,
            tools=tools,
            force_tool=STRUCTURED_OUTPUT_TOOL if schema is not None else None,
            timeout_s=policy.timeout_s,
        )

    @staticmethod
    def _parse(schema: type[T], response: LLMResponse) -> tuple[T | None, str]:
        for call in response.tool_calls:
            if call.name == STRUCTURED_OUTPUT_TOOL:
                try:
                    return schema.model_validate(dict(call.input)), ""
                except ValidationError as err:
                    return None, f"{err.error_count()} validation error(s)"
        return None, "the model did not call the result tool"

    def _record(
        self,
        policy: AgentPolicy,
        trace_id: str,
        in_tok: int,
        out_tok: int,
        started: float,
        attempts: int,
        outcome: str,
    ) -> None:
        latency = time.monotonic() - started
        rec = UsageRecord(
            trace_id=trace_id,
            agent=policy.agent,
            model=policy.model,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_s=latency,
            attempts=attempts,
            outcome=outcome,
            at=self._clock(),
        )
        self.usage.record(rec)
        self.tracer.emit(
            {
                "trace_id": trace_id,
                "agent": policy.agent,
                "model": policy.model,
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "latency_s": round(latency, 3),
                "attempts": attempts,
                "outcome": outcome,
            }
        )
