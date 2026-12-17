"""The model adapters: the local one against a fake HTTP server on loopback, the hosted one against an
`httpx.MockTransport` the test owns; no hosted model is ever called."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest

from pager_duel.ledger import BudgetLedger, KeyRing
from pager_duel.models import (
    KNOWN_MODELS,
    BudgetExhausted,
    HostedAnthropicAdapter,
    HostedKeyError,
    LocalOpenAIAdapter,
    ModelAdapter,
    ModelCallError,
    ModelIdentityError,
    ModelSpec,
    ToolSpec,
    Usage,
    resolve_model,
)

MODEL = "qwen4-35b"
HOSTED_KEY = "sk-ant-test-key-not-real"
"""A synthetic key: every hosted test answers its own requests, so this is never a credential."""

SCRIPTED: list[tuple[int, dict[str, str], object]] = []
REQUESTS: list[dict[str, Any]] = []
SCRIPT_LOCK = threading.Lock()

HANG = sentinel("HANG")
"""A scripted payload that makes the server hold the connection open, so the client times out."""

_ADAPTER_SATISFIES_THE_PROTOCOL: ModelAdapter = LocalOpenAIAdapter("http://127.0.0.1:1", MODEL)
"""A type-check-only pin: pyright fails here if the adapter ever drifts from the protocol."""

_HOSTED_SATISFIES_THE_PROTOCOL: ModelAdapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-opus-5-5")
"""The same pin for the hosted adapter."""


class _Handler(BaseHTTPRequestHandler):
    """Serves the scripted responses one per request and records what arrived."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        with SCRIPT_LOCK:
            REQUESTS.append({"path": self.path, "body": body})
            if SCRIPTED:
                status, headers, payload = SCRIPTED.pop(0)
            else:
                status, headers, payload = 200, {}, None
        if payload is HANG:
            time.sleep(5)
            payload = None
        if payload is None:
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        encoded = json.dumps(payload).encode()
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the fake server quiet."""

    def handle_error(self, request: object, client_address: object) -> None:
        """Swallow the broken-pipe noise of a timed-out client hanging up on the HANG handler."""


@pytest.fixture
def fake_server() -> Iterator[str]:
    """A loopback HTTP server whose responses the test scripts; stops when the test ends."""
    SCRIPTED.clear()
    REQUESTS.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def completion(
    text: str | None = None,
    tool_calls: list[dict[str, Any]] | None = None,
    usage: dict[str, Any] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """One OpenAI-style chat completion body."""
    message: dict[str, Any] = {"content": text}
    if tool_calls is not None:
        message["tool_calls"] = tool_calls
    body: dict[str, Any] = {"choices": [{"message": message}]}
    if usage is not None:
        body["usage"] = usage
    if model is not None:
        body["model"] = model
    return body


def script(status: int, payload: object, headers: dict[str, str] | None = None) -> None:
    """Queue one response for the fake server to serve, in order."""
    SCRIPTED.append((status, headers or {}, payload))


def test_retry_on_429_honoring_retry_after(fake_server: str) -> None:
    script(429, None, {"Retry-After": "2"})
    script(200, completion(text="hello"))
    slept: list[float] = []
    adapter = LocalOpenAIAdapter(fake_server, MODEL, sleep=slept.append)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert result.text == "hello"
    assert len(REQUESTS) == 2
    assert slept == [2.0]


def test_retry_gives_up_after_max_retries(fake_server: str) -> None:
    for _ in range(4):
        script(429, None)
    slept: list[float] = []
    adapter = LocalOpenAIAdapter(fake_server, MODEL, sleep=slept.append)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert len(REQUESTS) == 4
    assert slept == [1.0, 2.0, 4.0]


def test_no_retry_on_400(fake_server: str) -> None:
    script(400, {"error": {"message": "bad model"}})
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert len(REQUESTS) == 1


def test_timeout_raises(fake_server: str) -> None:
    """Every attempt hangs; each one must time out and be retried, and the whole call must stay near 4x0.3 s."""
    for _ in range(4):
        script(200, HANG)
    adapter = LocalOpenAIAdapter(fake_server, MODEL, timeout_s=0.3, sleep=lambda seconds: None)
    started = time.monotonic()
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert len(REQUESTS) == 4
    assert time.monotonic() - started < 5.0


def test_usage_is_returned_for_cost_tracking(fake_server: str) -> None:
    script(200, completion(text="hi", usage={"prompt_tokens": 120, "completion_tokens": 8}))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert result.usage == Usage(input_tokens=120, output_tokens=8)


def test_tool_calls_come_back_parsed(fake_server: str) -> None:
    script(
        200,
        completion(
            tool_calls=[
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {"name": "k8s_list", "arguments": '{"kind": "Deployment"}'},
                }
            ]
        ),
    )
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert [(call.id, call.name, call.arguments) for call in result.tool_calls] == [
        ("call_1", "k8s_list", {"kind": "Deployment"})
    ]


def test_tools_are_sent_in_the_openai_shape(fake_server: str) -> None:
    script(200, completion(text="ok"))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    spec = ToolSpec(name="k8s_list", description="List resources", input_schema={"type": "object"})
    adapter.complete([{"role": "user", "content": "hi"}], [spec], model=MODEL)
    assert REQUESTS[0]["body"]["tools"] == [
        {
            "type": "function",
            "function": {"name": "k8s_list", "description": "List resources", "parameters": {"type": "object"}},
        }
    ]


def test_empty_tool_list_is_omitted_from_the_request(fake_server: str) -> None:
    script(200, completion(text="ok"))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert "tools" not in REQUESTS[0]["body"]


def test_an_answer_with_the_requested_model_name_is_a_normal_result(fake_server: str) -> None:
    script(200, completion(text="hi", model=MODEL))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert result.model == MODEL


def test_a_local_answer_with_a_different_model_is_an_identity_error_and_not_retried(fake_server: str) -> None:
    """Issue #87: a local server that holds one model answers every request with it. An answer
    naming a different model than asked is a `ModelIdentityError` — never a `ModelCallError` the
    agent loop could take as a step failure — and it is not retried."""
    script(200, completion(text="hello", model="qwen4-35b-20260101"))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    with pytest.raises(ModelIdentityError) as raised:
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    message = str(raised.value)
    assert "qwen4-35b-20260101" in message, "the error names the model that answered"
    assert MODEL in message, "the error names the requested model"
    assert fake_server in message, "the error names the server"
    assert not isinstance(raised.value, ModelCallError)
    assert len(REQUESTS) == 1, "the identity error is not retried: exactly one request was made"


def test_result_falls_back_to_the_requested_model_when_the_server_names_none(fake_server: str) -> None:
    script(200, completion(text="hi"))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert result.model == MODEL


def test_retry_after_is_capped(fake_server: str) -> None:
    script(429, None, {"Retry-After": "86400"})
    script(200, completion(text="ok"))
    slept: list[float] = []
    adapter = LocalOpenAIAdapter(fake_server, MODEL, sleep=slept.append)
    adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert slept == [60.0]


def test_max_retries_is_clamped_at_zero(fake_server: str) -> None:
    script(429, None)
    adapter = LocalOpenAIAdapter(fake_server, MODEL, max_retries=-1, sleep=lambda seconds: None)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert len(REQUESTS) == 1


def test_tool_call_arguments_that_are_not_a_string_are_a_model_call_error(fake_server: str) -> None:
    script(
        200,
        completion(tool_calls=[{"id": "c1", "function": {"name": "k8s_list", "arguments": {"kind": "Deployment"}}}]),
    )
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)


def test_usage_that_is_not_a_number_is_a_model_call_error(fake_server: str) -> None:
    script(200, completion(text="hi", usage={"prompt_tokens": None}))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)


def anthropic_message(
    content: list[dict[str, Any]] | None = None,
    usage: dict[str, Any] | None = None,
    *,
    stop_reason: str | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """One Anthropic Messages body; the defaults are a plain text answer."""
    body: dict[str, Any] = {"content": content if content is not None else [{"type": "text", "text": "hi"}]}
    if usage is not None:
        body["usage"] = usage
    if stop_reason is not None:
        body["stop_reason"] = stop_reason
    if model is not None:
        body["model"] = model
    return body


def hosted_transport(
    *responses: tuple[int, object, dict[str, str]],
) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    """A transport serving the scripted (status, payload, headers) responses in order and recording what arrived."""
    captured: list[httpx.Request] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        status, payload, headers = queue.pop(0)
        return httpx.Response(status, json=payload, headers=headers)

    return httpx.MockTransport(handler), captured


def test_the_hosted_adapter_ignores_the_base_url_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9932")
    transport, captured = hosted_transport((200, anthropic_message(), {}))
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
    adapter.complete([{"role": "user", "content": "hi"}], [])
    assert str(captured[0].url) == "https://api.anthropic.com/v1/messages"
    assert captured[0].headers["x-api-key"] == HOSTED_KEY
    assert captured[0].headers["anthropic-version"] == "2026-10-21"


def test_the_hosted_adapter_converts_the_openai_shaped_messages() -> None:
    transport, captured = hosted_transport((200, anthropic_message(), {}))
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
    spec = ToolSpec(name="k8s_list", description="List resources", input_schema={"type": "object"})
    adapter.complete(
        [
            {"role": "system", "content": "You are on call."},
            {"role": "system", "content": "Be terse."},
            {"role": "user", "content": "check the shop"},
            {
                "role": "assistant",
                "content": "looking",
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "k8s_list", "arguments": '{"kind": "Deployment"}'},
                    },
                    {
                        "id": "call_2",
                        "type": "function",
                        "function": {"name": "k8s_list", "arguments": '{"namespace": "shop"}'},
                    },
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": "2 deployments"},
            {"role": "tool", "tool_call_id": "call_2", "content": "no pods"},
        ],
        [spec],
    )
    assert json.loads(captured[0].content) == {
        "model": "claude-sonnet-5-5",
        "max_tokens": 16000,
        "stream": False,
        "system": [
            {"type": "text", "text": "You are on call.\n\nBe terse.", "cache_control": {"type": "ephemeral"}},
        ],
        "messages": [
            {"role": "user", "content": "check the shop"},
            {
                "role": "assistant",
                "content": [
                    {"type": "text", "text": "looking"},
                    {"type": "tool_use", "id": "call_1", "name": "k8s_list", "input": {"kind": "Deployment"}},
                    {"type": "tool_use", "id": "call_2", "name": "k8s_list", "input": {"namespace": "shop"}},
                ],
            },
            {
                "role": "user",
                "content": [
                    {"type": "tool_result", "tool_use_id": "call_1", "content": "2 deployments"},
                    {
                        "type": "tool_result",
                        "tool_use_id": "call_2",
                        "content": "no pods",
                        "cache_control": {"type": "ephemeral"},
                    },
                ],
            },
        ],
        "tools": [{"name": "k8s_list", "description": "List resources", "input_schema": {"type": "object"}}],
    }


def test_the_history_breakpoint_is_on_the_last_message() -> None:
    transport, captured = hosted_transport((200, anthropic_message(), {}))
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
    adapter.complete(
        [
            {"role": "system", "content": "You are on call."},
            {"role": "user", "content": "check the shop"},
        ],
        [],
    )
    body = json.loads(captured[0].content)
    assert body["messages"][-1] == {
        "role": "user",
        "content": [{"type": "text", "text": "check the shop", "cache_control": {"type": "ephemeral"}}],
    }
    assert json.dumps(body).count("ephemeral") == 2


def test_the_hosted_adapter_prices_a_call_from_the_usage() -> None:
    transport, _captured = hosted_transport(
        (
            200,
            anthropic_message(
                usage={
                    "input_tokens": 1000,
                    "cache_creation_input_tokens": 2000,
                    "cache_read_input_tokens": 300000,
                    "output_tokens": 500,
                }
            ),
            {},
        )
    )
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
    result = adapter.complete([{"role": "user", "content": "hi"}], [])
    expected = (1000 * 2.0 + 2000 * 2.5 + 300000 * 0.10 + 500 * 10.0) / 1e6
    assert result.usage.cost_usd == pytest.approx(expected, abs=1e-10)
    assert (result.usage.input_tokens, result.usage.output_tokens) == (1000, 500)
    assert result.usage.cache_read_input_tokens == 300000
    assert result.usage.cache_creation_input_tokens == 2000


def test_an_auth_or_credit_failure_is_a_key_error() -> None:
    for status, payload in (
        (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid key"}}),
        (403, {"type": "error", "error": {"type": "permission_error", "message": "no access"}}),
        (400, {"type": "error", "error": {"type": "credit_exhausted", "message": "credit too low"}}),
    ):
        transport, captured = hosted_transport((status, payload, {}))
        adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
        with pytest.raises(HostedKeyError) as raised:
            adapter.complete([{"role": "user", "content": "hi"}], [])
        assert len(captured) == 1
        assert HOSTED_KEY not in str(raised.value)
    transport, captured = hosted_transport(
        (400, {"type": "error", "error": {"type": "invalid_request_error", "message": "bad model"}}, {})
    )
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport)
    with pytest.raises(ModelCallError) as raised:
        adapter.complete([{"role": "user", "content": "hi"}], [])
    assert not isinstance(raised.value, HostedKeyError)
    assert len(captured) == 1
    assert HOSTED_KEY not in str(raised.value)


def test_a_key_failure_switches_without_consuming_a_retry_and_commits_only_the_success(
    tmp_path: Path,
) -> None:
    """A 401 on the first key is answered by the ring switching to the second: the same request is
    re-sent without consuming the retry budget, and only the successful call's cost is committed."""
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    ring = KeyRing(["sk-ant-synthetic-one", "sk-ant-synthetic-two"], ledger)
    transport, captured = hosted_transport(
        (401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid key"}}, {}),
        (200, anthropic_message(usage={"input_tokens": 100, "output_tokens": 50}), {}),
    )
    adapter = HostedAnthropicAdapter(
        ring.current_key(),
        "claude-sonnet-5-5",
        transport=transport,
        ring=ring,
        budget=ledger,
        max_retries=0,
    )
    result = adapter.complete([{"role": "user", "content": "hi"}], [])
    assert result.text == "hi"
    assert len(captured) == 2, "the re-send happens even with zero retries left: a key switch is not a retry"
    assert captured[0].headers["x-api-key"] == "sk-ant-synthetic-one"
    assert captured[1].headers["x-api-key"] == "sk-ant-synthetic-two"
    expected = (100 * 2.0 + 50 * 10.0) / 1e6
    assert ledger.committed_usd() == pytest.approx(expected, abs=1e-12), "only the successful call is committed"
    assert ledger.key_switches() == [1]
    ledger.close()


def test_every_key_failing_is_a_clean_error_with_no_key_material(tmp_path: Path) -> None:
    """Every key 401ing stops the run with a `ModelCallError` saying every hosted key failed:
    never a silent skip, and no key material anywhere in the message."""
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    ring = KeyRing(["sk-ant-synthetic-one", "sk-ant-synthetic-two"], ledger)
    rejected: tuple[int, object, dict[str, str]] = (
        401,
        {"type": "error", "error": {"type": "authentication_error", "message": "invalid key"}},
        {},
    )
    transport, captured = hosted_transport(rejected, rejected)
    adapter = HostedAnthropicAdapter(
        ring.current_key(), "claude-sonnet-5-5", transport=transport, ring=ring, budget=ledger
    )
    with pytest.raises(ModelCallError) as raised:
        adapter.complete([{"role": "user", "content": "hi"}], [])
    message = str(raised.value)
    assert "every hosted key failed" in message
    assert "sk-ant-synthetic" not in message
    assert len(captured) == 2, "each key got exactly one request"
    assert ledger.committed_usd() == 0.0
    ledger.close()


def test_the_next_call_after_a_switch_starts_on_the_healthy_key(tmp_path: Path) -> None:
    """A key switch outlives the call that made it: the next `complete` starts on the ring's key,
    so the dead key is never re-sent and the healthy key is never starved."""
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    ring = KeyRing(["sk-ant-synthetic-one", "sk-ant-synthetic-two"], ledger)
    rejected: tuple[int, object, dict[str, str]] = (
        401,
        {"type": "error", "error": {"type": "authentication_error", "message": "invalid key"}},
        {},
    )
    transport, captured = hosted_transport(
        rejected,
        (200, anthropic_message(usage={"input_tokens": 100, "output_tokens": 50}), {}),
        (200, anthropic_message(usage={"input_tokens": 100, "output_tokens": 50}), {}),
    )
    adapter = HostedAnthropicAdapter(
        ring.current_key(), "claude-sonnet-5-5", transport=transport, ring=ring, budget=ledger, max_retries=0
    )
    adapter.complete([{"role": "user", "content": "hi"}], [])
    adapter.complete([{"role": "user", "content": "hi"}], [])
    assert [request.headers["x-api-key"] for request in captured] == [
        "sk-ant-synthetic-one",
        "sk-ant-synthetic-two",
        "sk-ant-synthetic-two",
    ]
    ledger.close()


def test_a_ledger_past_the_margin_refuses_before_any_request(tmp_path: Path) -> None:
    """The budget is checked before the call, never after: a ledger at the safety margin raises
    `BudgetExhausted` and the transport records zero calls."""
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    ledger.commit(395.0, model="claude-sonnet-5-5")
    transport, captured = hosted_transport((200, anthropic_message(), {}))
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport, budget=ledger)
    with pytest.raises(BudgetExhausted):
        adapter.complete([{"role": "user", "content": "hi"}], [])
    assert captured == [], "the check happens before the request, so no request was sent"
    assert ledger.committed_usd() == 395.0, "nothing was committed"
    ledger.close()


def test_a_rate_limited_call_is_retried_and_then_answered() -> None:
    transport, captured = hosted_transport(
        (429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow down"}}, {"Retry-After": "2"}),
        (200, anthropic_message(), {}),
    )
    slept: list[float] = []
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport, sleep=slept.append)
    result = adapter.complete([{"role": "user", "content": "hi"}], [])
    assert result.text == "hi"
    assert len(captured) == 2
    assert slept == [2.0]
    exhausted: list[tuple[int, object, dict[str, str]]] = [(429, None, {})] * 4
    transport, captured = hosted_transport(*exhausted)
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport, sleep=lambda seconds: None)
    with pytest.raises(ModelCallError):
        adapter.complete([{"role": "user", "content": "hi"}], [])
    assert len(captured) == 4


def test_the_stop_reason_and_answered_model_ride_the_result() -> None:
    transport, _captured = hosted_transport(
        (
            200,
            anthropic_message(
                content=[
                    {"type": "text", "text": "I cannot"},
                    {"type": "text", "text": " help with that."},
                    {"type": "tool_use", "id": "tu_1", "name": "k8s_list", "input": {"kind": "Deployment"}},
                ],
                usage={"input_tokens": 10, "output_tokens": 20},
                stop_reason="refusal",
                model="claude-opus-5-5",
            ),
            {},
        )
    )
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-opus-5-5", transport=transport)
    result = adapter.complete([{"role": "user", "content": "hi"}], [])
    assert result.stop_reason == "refusal"
    assert result.model == "claude-opus-5-5"
    assert result.text == "I cannot help with that."
    assert [(call.id, call.name, call.arguments) for call in result.tool_calls] == [
        ("tu_1", "k8s_list", {"kind": "Deployment"})
    ]
    assert result.usage.cost_usd == pytest.approx((10 * 4.0 + 20 * 20.0) / 1e6, abs=1e-10)


def test_a_hosted_answer_with_a_different_model_raises_after_the_spend_is_committed(
    tmp_path: Path,
) -> None:
    """Issue #87: the hosted side stops the match on a wrong-model answer too — but the money
    already left the account, so the billed cost is committed to the ledger before the raise."""
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    transport, captured = hosted_transport(
        (200, anthropic_message(usage={"input_tokens": 100, "output_tokens": 50}, model="claude-opus-5-5"), {})
    )
    adapter = HostedAnthropicAdapter(HOSTED_KEY, "claude-sonnet-5-5", transport=transport, budget=ledger)
    with pytest.raises(ModelIdentityError) as raised:
        adapter.complete([{"role": "user", "content": "hi"}], [])
    message = str(raised.value)
    assert "claude-opus-5-5" in message, "the error names the model that answered"
    assert "claude-sonnet-5-5" in message, "the error names the requested model"
    assert not isinstance(raised.value, ModelCallError)
    assert len(captured) == 1, "the identity error is not retried"
    expected = (100 * 2.0 + 50 * 10.0) / 1e6
    assert ledger.committed_usd() == pytest.approx(expected, abs=1e-12), "the spend is committed before the raise"
    ledger.close()


def test_an_unpriced_model_is_refused_at_construction() -> None:
    with pytest.raises(ModelCallError, match="no hosted price"):
        HostedAnthropicAdapter(HOSTED_KEY, "claude-nobody-heard-of-it")


def test_resolve_model_knows_every_model_name() -> None:
    assert resolve_model("qwen4-35b") == ModelSpec(name="qwen4-35b", hosted=False)
    assert resolve_model("gpt-oss-120b") == ModelSpec(name="gpt-oss-120b", hosted=False)
    assert resolve_model("claude-opus-5-5") == ModelSpec(name="claude-opus-5-5", hosted=True)
    assert resolve_model("claude-sonnet-5-5") == ModelSpec(name="claude-sonnet-5-5", hosted=True)
    assert KNOWN_MODELS == ("qwen4-35b", "gpt-oss-120b", "claude-opus-5-5", "claude-sonnet-5-5")


def test_an_unknown_model_name_lists_the_known_ones() -> None:
    with pytest.raises(ValueError, match="not a known model") as raised:
        resolve_model("claude-nobody-heard-of-it")
    message = str(raised.value)
    for name in KNOWN_MODELS:
        assert name in message
