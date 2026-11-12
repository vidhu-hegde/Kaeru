"""LLM client port and adapters.

Everything that talks to a model goes through `LLMRunner` (llm/runner.py), which uses a client
from here. The runner never imports the Anthropic SDK; only `AnthropicClient` does. Tests use
`FakeClient`, so the offline suite never makes a network call (CLAUDE.md: external services sit
behind small interfaces with a real adapter and a fake one).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol


class TransientLLMError(Exception):
    """A failure that may succeed on retry: network error, timeout, rate limit, 5xx."""


class PermanentLLMError(Exception):
    """A failure a retry cannot fix: bad request, bad key, refused."""


@dataclass(frozen=True)
class ToolSpec:
    """A tool the model may call. Names must be on the agent's allow-list (llm/policy.py)."""

    name: str
    description: str
    input_schema: Mapping[str, Any]


@dataclass(frozen=True)
class ToolCall:
    name: str
    input: Mapping[str, Any]
    id: str = ""


@dataclass(frozen=True)
class LLMRequest:
    system: str
    messages: tuple[Mapping[str, Any], ...]
    model: str
    max_tokens: int
    tools: tuple[ToolSpec, ...] = ()
    force_tool: str | None = (
        None  # make the model call exactly this tool (structured output)
    )
    timeout_s: float = 30.0


@dataclass(frozen=True)
class LLMResponse:
    text: str
    tool_calls: tuple[ToolCall, ...]
    input_tokens: int
    output_tokens: int
    model: str
    stop_reason: str = "end_turn"


class LLMClient(Protocol):
    def complete(self, request: LLMRequest) -> LLMResponse: ...


class AnthropicClient:
    """The real adapter: Claude through the `anthropic` SDK (checked against SDK 2.8).

    The SDK's own retries are turned off (`max_retries=0`): the runner owns retry and backoff,
    so every attempt is counted and traced in one place.
    """

    def __init__(
        self, api_key: str | None = None, sdk_client: Any | None = None
    ) -> None:
        if sdk_client is None:
            import anthropic  # imported here so the rest of the project doesn't need a key

            sdk_client = anthropic.Anthropic(api_key=api_key, max_retries=0)
        self._sdk = sdk_client

    def complete(self, request: LLMRequest) -> LLMResponse:
        import anthropic

        kwargs: dict[str, Any] = {
            "model": request.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [dict(m) for m in request.messages],
            "timeout": request.timeout_s,
        }
        if request.tools:
            kwargs["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": dict(t.input_schema),
                }
                for t in request.tools
            ]
        if request.force_tool:
            kwargs["tool_choice"] = {"type": "tool", "name": request.force_tool}
        try:
            message = self._sdk.messages.create(**kwargs)
        except (
            anthropic.APIConnectionError,  # includes APITimeoutError
            anthropic.RateLimitError,
            anthropic.InternalServerError,
        ) as err:
            raise TransientLLMError(str(err)) from err
        except anthropic.APIStatusError as err:
            if err.status_code in (408, 409, 429) or err.status_code >= 500:
                raise TransientLLMError(str(err)) from err
            raise PermanentLLMError(str(err)) from err
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in message.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(ToolCall(block.name, dict(block.input), block.id))
        return LLMResponse(
            text="".join(text_parts),
            tool_calls=tuple(calls),
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
            model=message.model,
            stop_reason=message.stop_reason or "",
        )


class FakeClient:
    """A scripted client for tests: returns queued responses, or calls `handler(request)`.

    A queued item may be an `LLMResponse` or an exception instance, which is raised, so tests
    can script "timeout, timeout, then success". Every request is kept in `requests`.
    """

    def __init__(
        self,
        script: Sequence[LLMResponse | Exception] = (),
        handler: Callable[[LLMRequest], LLMResponse] | None = None,
    ) -> None:
        self._script = list(script)
        self._handler = handler
        self.requests: list[LLMRequest] = []

    def complete(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._script:
            item = self._script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        if self._handler is not None:
            return self._handler(request)
        raise PermanentLLMError("FakeClient has no more scripted responses")


def text_response(
    text: str, input_tokens: int = 10, output_tokens: int = 5, model: str = "fake"
) -> LLMResponse:
    return LLMResponse(text, (), input_tokens, output_tokens, model)


def tool_response(
    name: str,
    payload: Mapping[str, Any],
    input_tokens: int = 10,
    output_tokens: int = 5,
    model: str = "fake",
) -> LLMResponse:
    return LLMResponse(
        "",
        (ToolCall(name, dict(payload), "tool-1"),),
        input_tokens,
        output_tokens,
        model,
        "tool_use",
    )
