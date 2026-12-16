"""The model adapter: the one place a provider's shapes exist.

`ModelAdapter` is the boundary every agent talks to; `LocalOpenAIAdapter` speaks
OpenAI-style `/v1/chat/completions` over plain HTTP, the dialect the local model
servers use. No provider SDK type crosses this module: callers see `StepResult`,
`ToolCall` and `Usage` and nothing else.

Every call: a 300 s timeout by default, backoff retry on 429, 5xx, timeouts and
connection errors honoring `Retry-After` (max 3 retries), 4xx never retried.
Tests and CI never call a hosted model.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol, cast

import httpx

DEFAULT_TIMEOUT_S = 300.0
DEFAULT_MAX_RETRIES = 3
BACKOFF_BASE_S = 1.0
RETRY_AFTER_MAX_S = 60.0
"""The most sleep a server-chosen `Retry-After` may ask for; beyond this the backoff schedule takes over."""


class ModelCallError(Exception):
    """The model server did not answer the call: a 4xx, or retries exhausted, a timeout or a bad body."""


@dataclass(frozen=True, slots=True)
class Usage:
    """What one call cost, for the budget ledger and the recording's cost event."""

    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class ToolCall:
    """One tool the model asked for, its arguments already parsed into a dict."""

    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class StepResult:
    """One model call's answer: what it said, what it asked for, what it cost, how long it took, who answered.

    `model` is the name the server answered with, so a recording holds what actually played the step;
    when the server names no model it falls back to the name that was requested.
    """

    text: str | None
    tool_calls: list[ToolCall]
    usage: Usage
    latency_s: float
    model: str


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """A tool offered to the model; the adapter serializes it into the request's wire shape."""

    name: str
    description: str
    input_schema: dict[str, Any]


class ModelAdapter(Protocol):
    """What an agent needs of a model: one call, one parsed result."""

    def complete(
        self, messages: list[dict[str, Any]], tools: list[ToolSpec], *, model: str | None = None
    ) -> StepResult: ...


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """How long to wait before the next try: the server's `Retry-After` when it states one, else backoff.

    A server-chosen value is capped at `RETRY_AFTER_MAX_S` so no answer can park the match inside a sleep.
    """
    header = response.headers.get("Retry-After", "")
    try:
        return min(max(0.0, float(header)), RETRY_AFTER_MAX_S)
    except ValueError:
        return BACKOFF_BASE_S * 2**attempt


def _parse_tool_call(raw: object) -> ToolCall:
    """One wire tool call as a `ToolCall`; the arguments are JSON the model produced, so they are checked."""
    if not isinstance(raw, dict):
        raise ModelCallError(f"the model sent a tool call that is not an object: {raw!r}")
    call = cast("dict[str, Any]", raw)
    function = cast("dict[str, Any]", call.get("function") or {})
    name = function.get("name")
    if not isinstance(name, str) or not name:
        raise ModelCallError(f"the model sent a tool call without a name: {raw!r}")
    arguments = function.get("arguments") or "{}"
    if not isinstance(arguments, str):
        raise ModelCallError(f"the tool call for {name!r} carried arguments that are not a JSON string")
    try:
        parsed = json.loads(arguments)
    except json.JSONDecodeError as exc:
        raise ModelCallError(f"the tool call for {name!r} carried arguments that are not JSON") from exc
    if not isinstance(parsed, dict):
        raise ModelCallError(f"the tool call for {name!r} carried arguments that are not an object")
    return ToolCall(id=str(call.get("id", "")), name=name, arguments=cast("dict[str, Any]", parsed))


class LocalOpenAIAdapter:
    """The local model server's OpenAI-style endpoint, over plain httpx.

    `sleep` and `timeout_s` are injectable so tests run fast and deterministically;
    the defaults are the production values. A fresh HTTP client is used per call:
    a match is tens of calls, and nothing is kept open between them.
    """

    def __init__(
        self,
        base_url: str,
        model: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_retries: int = DEFAULT_MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max(0, max_retries)
        self._sleep = sleep

    def complete(
        self, messages: list[dict[str, Any]], tools: list[ToolSpec], *, model: str | None = None
    ) -> StepResult:
        """One chat completion, retried per the project's retry rule; raises `ModelCallError` when it cannot answer."""
        requested = model or self.model
        body: dict[str, Any] = {"model": requested, "messages": messages, "stream": False}
        if tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {"name": spec.name, "description": spec.description, "parameters": spec.input_schema},
                }
                for spec in tools
            ]
        started = time.perf_counter()
        response = self._post_with_retries(body)
        text, tool_calls, usage, answered = _parse_completion(response)
        return StepResult(
            text=text,
            tool_calls=tool_calls,
            usage=usage,
            latency_s=time.perf_counter() - started,
            model=answered or requested,
        )

    def _post_with_retries(self, body: dict[str, Any]) -> httpx.Response:
        """POST the body until the server answers with something that is not retriable, or retries run out."""
        attempt = 0
        while True:
            try:
                with httpx.Client(timeout=self.timeout_s) as client:
                    response = client.post(f"{self.base_url}/v1/chat/completions", json=body)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                if attempt >= self.max_retries:
                    raise ModelCallError(f"the model server call failed: {exc}") from exc
                self._sleep(BACKOFF_BASE_S * 2**attempt)
                attempt += 1
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt >= self.max_retries:
                    raise ModelCallError(
                        f"the model server kept answering {response.status_code} after {self.max_retries} retries"
                    )
                self._sleep(_retry_delay(response, attempt))
                attempt += 1
                continue
            if response.status_code >= 400:
                raise ModelCallError(f"the model server answered {response.status_code}: {response.text[:200]}")
            return response


def _token_count(usage_data: dict[str, Any], key: str) -> int:
    """One usage field as a token count; a server that reports anything else has answered malformed."""
    value = usage_data.get(key, 0)
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ModelCallError(f"the model server reported {key}={value!r}, which is not a token count") from exc


def _parse_completion(
    response: httpx.Response,
) -> tuple[str | None, list[ToolCall], Usage, str | None]:
    """One 2xx chat-completion body as (text, tool calls, usage, the model name the server answered with);
    anything malformed is a `ModelCallError`."""
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise ModelCallError("the model server answered with a body that is not JSON") from exc
    if not isinstance(data, dict):
        raise ModelCallError(f"the model server answered with a body that is not an object: {str(data)[:200]}")
    body = cast("dict[str, Any]", data)
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ModelCallError(f"the model server answered without choices: {str(body)[:200]}")
    first = cast("list[Any]", choices)[0]
    if not isinstance(first, dict):
        raise ModelCallError("the model server answered with a choice that is not an object")
    choice = cast("dict[str, Any]", first)
    message = cast("dict[str, Any]", choice.get("message") or {})
    raw_calls = cast("list[Any]", message.get("tool_calls") or [])
    tool_calls = [_parse_tool_call(call) for call in raw_calls]
    usage_data = cast("dict[str, Any]", body.get("usage") or {})
    usage = Usage(
        input_tokens=_token_count(usage_data, "prompt_tokens"),
        output_tokens=_token_count(usage_data, "completion_tokens"),
    )
    text = message.get("content")
    answered = body.get("model")
    answered_model = answered if isinstance(answered, str) and answered else None
    return (text if isinstance(text, str) else None), tool_calls, usage, answered_model
