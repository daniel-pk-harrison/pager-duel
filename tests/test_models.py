"""The local OpenAI-style adapter against a fake HTTP server on loopback; no hosted model is ever called."""

import json
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from pager_duel.models import LocalOpenAIAdapter, ModelAdapter, ModelCallError, ToolSpec, Usage

MODEL = "qwen4-35b"

SCRIPTED: list[tuple[int, dict[str, str], object]] = []
REQUESTS: list[dict[str, Any]] = []
SCRIPT_LOCK = threading.Lock()

HANG = sentinel("HANG")
"""A scripted payload that makes the server hold the connection open, so the client times out."""

_ADAPTER_SATISFIES_THE_PROTOCOL: ModelAdapter = LocalOpenAIAdapter("http://127.0.0.1:1", MODEL)
"""A type-check-only pin: pyright fails here if the adapter ever drifts from the protocol."""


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


def test_result_holds_the_model_name_the_server_answered_with(fake_server: str) -> None:
    script(200, completion(text="hi", model="some-other-model"))
    adapter = LocalOpenAIAdapter(fake_server, MODEL)
    result = adapter.complete([{"role": "user", "content": "hi"}], [], model=MODEL)
    assert result.model == "some-other-model"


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
