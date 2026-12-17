"""The model adapter and the model registry: the one place a provider's shapes exist.

`ModelAdapter` is the boundary every agent talks to; `LocalOpenAIAdapter` speaks
OpenAI-style `/v1/chat/completions` over plain HTTP, the dialect the local model
servers use, and `HostedAnthropicAdapter` speaks the Anthropic Messages API
against `https://api.anthropic.com` itself. No provider SDK type crosses this
module: callers see `StepResult`, `ToolCall` and `Usage` and nothing else.
`resolve_model` is the registry the match command reads model names from.

Every call: a 300 s timeout by default, backoff retry on 429, 5xx, timeouts and
connection errors honoring `Retry-After` (max 3 retries), 4xx never retried.
Tests and CI never call a hosted model.
"""

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol, cast

import httpx

from pager_duel.ledger import AllKeysFailed, BudgetLedger, KeyRing

DEFAULT_TIMEOUT_S = 300.0
DEFAULT_MAX_RETRIES = 3
BACKOFF_BASE_S = 1.0
RETRY_AFTER_MAX_S = 60.0
"""The most sleep a server-chosen `Retry-After` may ask for; beyond this the backoff schedule takes over."""

ANTHROPIC_API_URL = "https://api.anthropic.com"
"""The hosted adapter's only address: it never reads an environment variable for where to send a call."""

ANTHROPIC_VERSION = "2026-10-21"
"""The `anthropic-version` header, verified against the current API versioning docs."""

HOSTED_MAX_TOKENS = 16000
"""The per-answer token cap: large enough for a step, small enough to stay under the HTTP timeout."""

ALL_KEYS_FAILED = "every hosted key failed; the run stops with an error, never a silent skip"
"""The message when the key ring is exhausted: clean, and naming no key material."""


class ModelCallError(Exception):
    """The model server did not answer the call: a 4xx, or retries exhausted, a timeout or a bad body."""


class ModelIdentityError(Exception):
    """The server answered as a different model than the one the match asked for (issue #87):
    the wrong model is answering, so the match stops.

    Deliberately not a `ModelCallError`: the agent loop must never be able to take it as a
    step-level failure to retry, record or stop on.
    """


class HostedKeyError(ModelCallError):
    """A hosted sign-in or credit failure: the key ring answers it by switching to the next key."""


class BudgetExhausted(ModelCallError):
    """The spend ledger reached the cap minus the safety margin: the program stops itself before the next call."""


@dataclass(frozen=True, slots=True)
class ModelPrice:
    """What one million tokens cost on a hosted model, in USD; the cost math and the reservation use these."""

    input_usd_per_mtok: float
    output_usd_per_mtok: float
    cache_read_usd_per_mtok: float
    cache_write_usd_per_mtok: float


HOSTED_PRICES: Mapping[str, ModelPrice] = {
    "claude-opus-5-5": ModelPrice(
        input_usd_per_mtok=4.0, output_usd_per_mtok=20.0, cache_read_usd_per_mtok=0.20, cache_write_usd_per_mtok=5.0
    ),
    "claude-sonnet-5-5": ModelPrice(
        input_usd_per_mtok=2.0, output_usd_per_mtok=10.0, cache_read_usd_per_mtok=0.10, cache_write_usd_per_mtok=2.50
    ),
}
"""The registry's hosted models, priced per million tokens; a cache write costs 1.25x the input rate."""


@dataclass(frozen=True, slots=True)
class ModelSpec:
    """One model the match command knows how to play: its registry name and where it runs."""

    name: str
    hosted: bool


KNOWN_MODELS: tuple[str, ...] = ("qwen4-35b", "gpt-oss-120b", "claude-opus-5-5", "claude-sonnet-5-5")
"""Every model name `--on-call` and `--breaker-model` accept."""

_MODEL_REGISTRY: Mapping[str, ModelSpec] = {
    "qwen4-35b": ModelSpec(name="qwen4-35b", hosted=False),
    "gpt-oss-120b": ModelSpec(name="gpt-oss-120b", hosted=False),
    "claude-opus-5-5": ModelSpec(name="claude-opus-5-5", hosted=True),
    "claude-sonnet-5-5": ModelSpec(name="claude-sonnet-5-5", hosted=True),
}


def resolve_model(name: str) -> ModelSpec:
    """One known model by its registry name; an unknown name is a `ValueError` listing the known ones."""
    spec = _MODEL_REGISTRY.get(name)
    if spec is None:
        raise ValueError(f"{name!r} is not a known model; the known models are: {', '.join(KNOWN_MODELS)}")
    return spec


@dataclass(frozen=True, slots=True)
class Usage:
    """What one call cost, for the budget ledger and the recording's cost event.

    A local call carries only the token counts; a hosted call also carries the
    cache counts and the dollar cost priced from the requested model's entry.
    """

    input_tokens: int
    output_tokens: int
    cost_usd: float | None = None
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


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
    when the server names no model it falls back to the name that was requested. `stop_reason` is the
    hosted API's own reason for stopping (a refusal, a tool call, an end of turn); a local call leaves it `None`.
    """

    text: str | None
    tool_calls: list[ToolCall]
    usage: Usage
    latency_s: float
    model: str
    stop_reason: str | None = None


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
        """One chat completion, retried per the project's retry rule; raises `ModelCallError` when it
        cannot answer and `ModelIdentityError` when the server answers as a different model than asked."""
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
        # Issue #87: a server that answers as a different model than asked would play the match
        # under the wrong name; the mismatch stops the match, outside the retry loop and never a step.
        if answered is not None and answered != requested:
            raise ModelIdentityError(
                f"the local model server at {self.base_url} answered as {answered!r}, "
                f"but the match asked for {requested!r}: the wrong model is answering"
            )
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


def _price_for(name: str) -> ModelPrice:
    """The price entry a requested model names; a model with no entry is a programming error, raised before any call can be billed."""
    price = HOSTED_PRICES.get(name)
    if price is None:
        raise ModelCallError(f"no hosted price for model {name!r}")
    return price


def _tool_use_blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    """One OpenAI-shaped assistant message's content as Anthropic blocks: a text block when there is text, then one `tool_use` per call."""
    blocks: list[dict[str, Any]] = []
    text = message.get("content")
    if isinstance(text, str) and text:
        blocks.append({"type": "text", "text": text})
    raw_calls = message.get("tool_calls")
    if not isinstance(raw_calls, list):
        return blocks
    for raw in cast("list[Any]", raw_calls):
        if not isinstance(raw, dict):
            raise ModelCallError(f"the history holds a tool call that is not an object: {raw!r}")
        call = cast("dict[str, Any]", raw)
        function = cast("dict[str, Any]", call.get("function") or {})
        name = function.get("name")
        if not isinstance(name, str) or not name:
            raise ModelCallError(f"the history holds a tool call without a name: {raw!r}")
        arguments = function.get("arguments") or "{}"
        if isinstance(arguments, str):
            try:
                parsed = json.loads(arguments)
            except json.JSONDecodeError as exc:
                raise ModelCallError(f"the tool call for {name!r} carried arguments that are not JSON") from exc
        else:
            parsed = arguments
        if not isinstance(parsed, dict):
            raise ModelCallError(f"the tool call for {name!r} carried arguments that are not an object")
        blocks.append({"type": "tool_use", "id": str(call.get("id", "")), "name": name, "input": parsed})
    return blocks


def _to_anthropic(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]]]:
    """The loop's OpenAI-shaped history as the Anthropic request's `system` parameter and `messages`.

    System messages become one cached system block, joined with blank lines when several; every
    consecutive run of tool messages merges into ONE user message of `tool_result` blocks; the last
    message's last block carries the history's cache breakpoint, the second of the two breakpoints.
    """
    system_parts: list[str] = []
    converted: list[dict[str, Any]] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        role = message.get("role")
        if role == "system":
            system_parts.append(str(message.get("content", "")))
            index += 1
        elif role == "assistant":
            converted.append({"role": "assistant", "content": _tool_use_blocks(message)})
            index += 1
        elif role == "tool":
            results: list[dict[str, Any]] = []
            while index < len(messages) and messages[index].get("role") == "tool":
                tool = messages[index]
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": str(tool.get("tool_call_id", "")),
                        "content": tool.get("content", ""),
                    }
                )
                index += 1
            converted.append({"role": "user", "content": results})
        else:
            converted.append({"role": "user", "content": message.get("content", "")})
            index += 1
    system: list[dict[str, Any]] | None = None
    if system_parts:
        system = [
            {"type": "text", "text": "\n\n".join(system_parts), "cache_control": {"type": "ephemeral"}},
        ]
    if converted:
        last = converted[-1]
        content = last["content"]
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if content:
            content = [*content[:-1], {**content[-1], "cache_control": {"type": "ephemeral"}}]
        last["content"] = content
    return system, converted


def _is_credit_exhausted(response: httpx.Response) -> bool:
    """Whether a 400 body is Anthropic's credit-exhausted error; a body that is not that is a plain 400."""
    try:
        data = response.json()
    except json.JSONDecodeError:
        return False
    if not isinstance(data, dict):
        return False
    error = cast("dict[str, Any]", data).get("error")
    if not isinstance(error, dict):
        return False
    return cast("dict[str, Any]", error).get("type") == "credit_exhausted"


def _parse_message(
    response: httpx.Response, price: ModelPrice
) -> tuple[str | None, list[ToolCall], Usage, str | None, str | None]:
    """One 2xx Messages body as (text, tool calls, usage, the model name the server answered with, the stop reason);
    anything malformed is a `ModelCallError`. The cost is priced from the requested model's entry, not the answered one."""
    try:
        data = response.json()
    except json.JSONDecodeError as exc:
        raise ModelCallError("the hosted model server answered with a body that is not JSON") from exc
    if not isinstance(data, dict):
        raise ModelCallError(f"the hosted model server answered with a body that is not an object: {str(data)[:200]}")
    body = cast("dict[str, Any]", data)
    content = body.get("content")
    if not isinstance(content, list):
        raise ModelCallError(f"the hosted model server answered without content: {str(body)[:200]}")
    text_parts: list[str] = []
    tool_calls: list[ToolCall] = []
    for raw in cast("list[Any]", content):
        if not isinstance(raw, dict):
            raise ModelCallError(f"the hosted model server sent a content block that is not an object: {raw!r}")
        block = cast("dict[str, Any]", raw)
        kind = block.get("type")
        if kind == "text":
            text = block.get("text")
            if isinstance(text, str):
                text_parts.append(text)
        elif kind == "tool_use":
            name = block.get("name")
            if not isinstance(name, str) or not name:
                raise ModelCallError(f"the hosted model sent a tool call without a name: {raw!r}")
            arguments = block.get("input")
            if not isinstance(arguments, dict):
                raise ModelCallError(f"the tool call for {name!r} carried an input that is not an object")
            tool_calls.append(
                ToolCall(id=str(block.get("id", "")), name=name, arguments=cast("dict[str, Any]", arguments))
            )
    usage_data = cast("dict[str, Any]", body.get("usage") or {})
    input_tokens = _token_count(usage_data, "input_tokens")
    output_tokens = _token_count(usage_data, "output_tokens")
    cache_read = _token_count(usage_data, "cache_read_input_tokens")
    cache_write = _token_count(usage_data, "cache_creation_input_tokens")
    usage = Usage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cost_usd=(
            input_tokens * price.input_usd_per_mtok
            + output_tokens * price.output_usd_per_mtok
            + cache_read * price.cache_read_usd_per_mtok
            + cache_write * price.cache_write_usd_per_mtok
        )
        / 1e6,
        cache_read_input_tokens=cache_read,
        cache_creation_input_tokens=cache_write,
    )
    answered = body.get("model")
    answered_model = answered if isinstance(answered, str) and answered else None
    stop_reason = body.get("stop_reason")
    return (
        "".join(text_parts) if text_parts else None,
        tool_calls,
        usage,
        answered_model,
        stop_reason if isinstance(stop_reason, str) and stop_reason else None,
    )


class HostedAnthropicAdapter:
    """The Anthropic Messages API over plain httpx: the hosted side of the match.

    The address is the module constant and never an environment variable, so `ANTHROPIC_BASE_URL`
    cannot reroute a hosted match even when it is set. The key starts as a constructor argument
    and, with a ring, is the ring's current key at the start of every call; it is sent only as the
    `x-api-key` header and never written into an exception, a log or a returned value.
    `sleep` and `timeout_s` are injectable so tests run fast and deterministically; `transport`
    lets a test answer every request itself.

    Spend is enforced here, per call: with a `budget`, the ledger is checked before every request
    (`BudgetExhausted` at the safety margin, so a call in flight always completes and is recorded)
    and a 2xx answer's cost is committed under the requested model's registry name. Spend is never
    refunded: a retry after a timeout that still billed counts twice — the design's stated rule.
    With a `ring`, a sign-in or credit failure moves to the next key and re-sends the same request;
    the switch does not consume the retry budget, and every key failing is a clean `ModelCallError`
    that names no key material.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_s: float = DEFAULT_TIMEOUT_S,
        max_retries: int = DEFAULT_MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
        transport: httpx.BaseTransport | None = None,
        ring: KeyRing | None = None,
        budget: BudgetLedger | None = None,
    ) -> None:
        _price_for(model)
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self.max_retries = max(0, max_retries)
        self._sleep = sleep
        self._transport = transport
        self.ring = ring
        self.budget = budget

    def complete(
        self, messages: list[dict[str, Any]], tools: list[ToolSpec], *, model: str | None = None
    ) -> StepResult:
        """One Messages call, retried per the project's retry rule; raises `ModelCallError` when it
        cannot answer and `ModelIdentityError` when the server answers as a different model than asked."""
        requested = model or self.model
        price = _price_for(requested)
        system, converted = _to_anthropic(messages)
        body: dict[str, Any] = {
            "model": requested,
            "max_tokens": HOSTED_MAX_TOKENS,
            "stream": False,
            "messages": converted,
        }
        if system is not None:
            body["system"] = system
        if tools:
            body["tools"] = [
                {"name": spec.name, "description": spec.description, "input_schema": spec.input_schema}
                for spec in tools
            ]
        started = time.perf_counter()
        response = self._post_with_retries(body)
        text, tool_calls, usage, answered, stop_reason = _parse_message(response, price)
        if self.budget is not None and usage.cost_usd is not None:
            self.budget.commit(usage.cost_usd, model=requested)
        # Issue #87: the money for an answer that bills has already left the account, so the
        # commit above runs before the identity raise — the ledger tells the truth, and the
        # mismatch still stops the match, outside the retry loop and never a step.
        if answered is not None and answered != requested:
            raise ModelIdentityError(
                f"the hosted model server answered as {answered!r}, "
                f"but the match asked for {requested!r}: the wrong model is answering"
            )
        return StepResult(
            text=text,
            tool_calls=tool_calls,
            usage=usage,
            latency_s=time.perf_counter() - started,
            model=answered or requested,
            stop_reason=stop_reason,
        )

    def _active_key(self) -> str:
        """The key this call starts with: the ring's current key when there is a ring, so a switch
        outlives the call that made it and the dead key is never re-sent.

        A ring whose every key already failed is the same clean `ModelCallError` as failing the
        last one mid-call: a message that names no key material.
        """
        if self.ring is None:
            return self.api_key
        try:
            return self.ring.current_key()
        except AllKeysFailed:
            raise ModelCallError(ALL_KEYS_FAILED) from None

    def _next_key(self, reason: str) -> str:
        """The next key after a sign-in failure, the switch recorded in the ledger.

        With no ring the failure is the key error itself. Past the last key every hosted key has
        failed: a clean `ModelCallError` saying so, never a silent skip and never key material.
        """
        if self.ring is None:
            raise HostedKeyError(reason)
        try:
            return self.ring.note_failure()
        except AllKeysFailed:
            raise ModelCallError(ALL_KEYS_FAILED) from None

    def _post_with_retries(self, body: dict[str, Any]) -> httpx.Response:
        """POST the body until the server answers with something that is not retriable, or retries run out."""
        key = self._active_key()
        attempt = 0
        while True:
            if self.budget is not None and self.budget.at_margin():
                raise BudgetExhausted("the spend ledger reached the safety margin: no more hosted calls")
            headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION}
            try:
                with httpx.Client(timeout=self.timeout_s, transport=self._transport) as client:
                    response = client.post(f"{ANTHROPIC_API_URL}/v1/messages", json=body, headers=headers)
            except (httpx.TimeoutException, httpx.ConnectError) as exc:
                if attempt >= self.max_retries:
                    raise ModelCallError(f"the hosted model call failed: {exc}") from exc
                self._sleep(BACKOFF_BASE_S * 2**attempt)
                attempt += 1
                continue
            if response.status_code in (401, 403):
                key = self._next_key(f"the hosted model server rejected the API key ({response.status_code})")
                continue
            if response.status_code == 400 and _is_credit_exhausted(response):
                key = self._next_key("the hosted model key has run out of credit")
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt >= self.max_retries:
                    raise ModelCallError(
                        f"the hosted model server kept answering {response.status_code} after {self.max_retries} retries"
                    )
                self._sleep(_retry_delay(response, attempt))
                attempt += 1
                continue
            if response.status_code >= 400:
                raise ModelCallError(f"the hosted model server answered {response.status_code}: {response.text[:200]}")
            return response
