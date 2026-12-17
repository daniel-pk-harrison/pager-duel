"""The monitoring read path: the real reader against the installed stack, and against fakes where the cluster adds nothing.

The live tests follow this directory's contract (conftest.py): they skip
without PAGER_DUEL_REAL_SHOP=1 and Docker, and reuse the session's one
cluster and one install. The fake-based tests need neither and run in the
fast suite everywhere, so the reader's own refusal gates are proven in CI
too — the MCP server's endpoint gate is the first gate, not the only one.
"""

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from pager_duel import install, monitoring
from pager_duel.tools import MONITORING_ENDPOINTS, MONITORING_EXAMPLES

# What a healthy Prometheus, Jaeger v3 and OpenSearch answer, for the fakes.
_ENVELOPE: dict[str, Any] = {"status": "success", "data": [], "hits": {"hits": []}}


class FakeForward:
    """Stands in for a referee-started port-forward: a loopback HTTP server that records every request.

    Write verbs are recorded and answered 405, so a reader that ever sent one
    shows up in `requests` instead of passing silently.
    """

    def __init__(self, payloads: dict[str, Any]) -> None:
        self._payloads = payloads
        self.requests: list[tuple[str, str]] = []
        self.local_port = 0
        self._httpd: HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._exited = False

    def poll(self) -> int | None:
        """Whether the forward's process has exited, like the real one's."""
        return 1 if self._exited else None

    def die(self) -> None:
        """Simulate the tunnel's process exiting after it had bound."""
        self._exited = True

    def serve(self) -> None:
        forward = self

        class Handler(BaseHTTPRequestHandler):
            def _record(self) -> None:
                forward.requests.append((self.command, self.path))

            def _answer(self, status: int, payload: object) -> None:
                self._record()
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                path = self.path.partition("?")[0]
                self._answer(200, forward._payloads.get(path, _ENVELOPE))

            def do_POST(self) -> None:
                self._answer(405, {"error": "the fake serves reads only"})

            def do_PUT(self) -> None:
                self._answer(405, {"error": "the fake serves reads only"})

            def do_DELETE(self) -> None:
                self._answer(405, {"error": "the fake serves reads only"})

            def log_message(self, format: str, *args: object) -> None:
                pass

        self._httpd = HTTPServer(("127.0.0.1", 0), Handler)
        self.local_port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None


def _fake_reader(payloads: dict[str, Any]) -> tuple[monitoring.MonitoringReaderImpl, FakeForward]:
    forward = FakeForward(payloads)
    forward.serve()
    reader = monitoring.MonitoringReaderImpl(
        install.KUBECONFIG, install.NAMESPACE, forward_factory=lambda service, port: forward
    )
    return reader, forward


def test_trace_query_uses_v3() -> None:
    """The trace query leaves through the v3 API path, and the older API is refused inside the reader."""
    reader, forward = _fake_reader(
        {"/jaeger/ui/api/v3/traces": {"result": {"resourceSpans": [{"resource": {"attributes": []}}]}}}
    )
    try:
        traces = reader.traces("/jaeger/ui/api/v3/traces?query.serviceName=frontend&query.searchDepth=5")
        with pytest.raises(monitoring.MonitoringRefused):
            reader.traces("/api/traces?service=frontend")
    finally:
        reader.stop()
    assert traces == [{"resource": {"attributes": []}}]
    assert forward.requests == [("GET", "/jaeger/ui/api/v3/traces?query.serviceName=frontend&query.searchDepth=5")]


_ENVELOPE_CASES: list[tuple[str, dict[str, Any], list[Any]]] = [
    (
        "/jaeger/ui/api/v3/traces",
        {"result": {"resourceSpans": [{"resource": {"attributes": []}}]}},
        [{"resource": {"attributes": []}}],
    ),
    ("/jaeger/ui/api/v3/trace-summaries", {"summaries": [{"traceID": "abc"}]}, [{"traceID": "abc"}]),
    ("/jaeger/ui/api/v3/services", {"services": ["frontend"]}, ["frontend"]),
    ("/jaeger/ui/api/v3/operations", {"operations": [{"name": "GET"}]}, [{"name": "GET"}]),
]


@pytest.mark.parametrize(("path", "payload", "expected"), _ENVELOPE_CASES)
def test_traces_returns_each_v3_endpoint_s_list(path: str, payload: dict[str, Any], expected: list[Any]) -> None:
    """Each allowed trace endpoint answers in its own v3 envelope, and the reader hands back that list and nothing else."""
    reader, _ = _fake_reader({path: payload})
    try:
        assert reader.traces(path) == expected
    finally:
        reader.stop()


def test_the_envelope_map_covers_exactly_the_allowed_trace_endpoints() -> None:
    """The reader's envelope map and the gate's fixed list are one to one, so an endpoint cannot join the list unhandled."""
    assert set(monitoring.TRACE_ENVELOPES) == set(MONITORING_ENDPOINTS["trace_query"])


def test_off_list_endpoint_is_refused_before_network() -> None:
    """An off-list path and an absolute URL stop inside the reader; the fake records no request.

    A non-read verb has no way in: the protocol's input is a path with its
    query string, and the reader sends GET only.
    """
    reader, forward = _fake_reader({})
    try:
        with pytest.raises(monitoring.MonitoringRefused):
            reader.metrics("/api/v1/series?match[]=up")
        with pytest.raises(monitoring.MonitoringRefused):
            reader.traces("http://example.com/jaeger/ui/api/v3/traces")
        with pytest.raises(monitoring.MonitoringRefused):
            reader.logs("/anything")
    finally:
        reader.stop()
    assert forward.requests == []


def test_every_health_probe_travels_the_fixed_endpoint_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """health()'s probes pass the same endpoint gate the agents' queries do: a probe off the list is refused and health goes false."""

    def fake_status_read(*args: object, **kwargs: object) -> SimpleNamespace:
        listing = (
            '{"status": {"numberReady": 1, "desiredNumberScheduled": 1, "readyReplicas": 1}, "spec": {"replicas": 1}}'
        )
        return SimpleNamespace(stdout=listing)

    monkeypatch.setattr(monitoring.subprocess, "run", fake_status_read)
    reader, forward = _fake_reader({})
    try:
        health = reader.health()
    finally:
        reader.stop()
    assert all(health.values()), f"a probe was refused or a workload unread: {health}"
    probed = {path.partition("?")[0] for _, path in forward.requests}
    listed = {path for paths in MONITORING_ENDPOINTS.values() for path in paths}
    assert probed <= listed


def test_a_forward_that_never_binds_terminates_its_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A bind that never completes ends its kubectl process before the call raises; nothing outlives the failed call."""

    class _NeverBindingProcess:
        def __init__(self) -> None:
            self.terminated = False

        def poll(self) -> int | None:
            return None

        def terminate(self) -> None:
            self.terminated = True

    process = _NeverBindingProcess()

    def fake_popen(*args: object, **kwargs: object) -> _NeverBindingProcess:
        return process

    monkeypatch.setattr(monitoring.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(monitoring, "FORWARD_BIND_TIMEOUT_S", 0.3)
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        with pytest.raises(RuntimeError, match="never came up"):
            reader.metrics("/api/v1/query?query=up")
    finally:
        reader.stop()
    assert process.terminated is True


def test_a_forward_that_died_after_binding_is_replaced_on_the_next_query() -> None:
    """A cached forward whose process exited is evicted, so the next query establishes a fresh one."""
    forwards: list[FakeForward] = []

    def make_forward(service: str, port: int) -> FakeForward:
        forward = FakeForward({"/api/v1/query": {"status": "success", "data": {"result": []}}})
        forward.serve()
        forwards.append(forward)
        return forward

    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE, forward_factory=make_forward)
    try:
        reader.metrics("/api/v1/query?query=up")
        assert len(forwards) == 1
        forwards[0].die()
        reader.metrics("/api/v1/query?query=up")
        assert len(forwards) == 2, "the dead forward was reused instead of replaced"
        assert forwards[1].requests == [("GET", "/api/v1/query?query=up")]
    finally:
        reader.stop()
    for forward in forwards:
        forward.stop()


def test_stop_attempts_every_forward_and_reraises_the_first_failure() -> None:
    """One forward whose stop() raises must not leak the rest: every forward is attempted, the map cleared, then the first error re-raised."""
    stopped: list[str] = []
    failure = RuntimeError("the port-forward would not die")

    class _DeadEndForward:
        """A forward listening on nothing: every query fails fast, yet the forward stays cached."""

        def __init__(self, service: str, dead_port: int) -> None:
            self._service = service
            self.local_port = dead_port

        def poll(self) -> int | None:
            return None

        def stop(self) -> None:
            stopped.append(self._service)
            if self._service == "prometheus":
                raise failure

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        dead_port = sock.getsockname()[1]

    def make_forward(service: str, port: int) -> _DeadEndForward:
        return _DeadEndForward(service, dead_port)

    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE, forward_factory=make_forward)
    for query, ask in (
        ("/api/v1/query?query=up", reader.metrics),
        ("/jaeger/ui/api/v3/services", reader.traces),
        ("/_search?q=*:*", reader.logs),
    ):
        with pytest.raises(httpx.ConnectError):
            ask(query)
    with pytest.raises(RuntimeError) as raised:
        reader.stop()
    assert raised.value is failure
    assert stopped == ["prometheus", "jaeger", "opensearch"]
    reader.stop()
    assert stopped == ["prometheus", "jaeger", "opensearch"], "the forwards were stopped twice: the map was not cleared"


def test_metric_query_returns_data(real_shop: None) -> None:
    """A real query against the installed Prometheus comes back as series."""
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        series = reader.metrics("/api/v1/query?query=up")
    finally:
        reader.stop()
    assert series, "the installed Prometheus answered no series for up"


def test_log_query_returns_data(real_shop: None) -> None:
    """A real search against the installed log store comes back as a list of entries."""
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        entries = reader.logs("/_search?q=*:*")
    finally:
        reader.stop()
    assert isinstance(entries, list)


def test_the_description_examples_return_data(real_shop: None) -> None:
    """Each monitoring tool's description teaches its example query; on the installed stack each one comes back with data."""
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        series = reader.metrics(MONITORING_EXAMPLES["metric_query"])
        traces = reader.traces(MONITORING_EXAMPLES["trace_query"])
        entries = reader.logs(MONITORING_EXAMPLES["log_query"])
    finally:
        reader.stop()
    assert series, "the metric example returned no series"
    assert traces, "the trace example returned no traces"
    assert entries, "the log example returned no entries"


def test_health_reports_every_inventory_component(real_shop: None) -> None:
    """health() names every monitoring component of the install record, and a healthy shop is all-true.

    The reading is patient on purpose. Two fresh-install runs on 2026-12-16
    read grafana False once, minutes after the readiness gate had passed; a
    20-minute watch and a loaded reproduction on 2026-12-17 never saw it
    again, and the kernel log shows no memory kill in either failed run. A
    single instantaneous read of a live shop is brittle; polling with a
    timeout is the honest assertion — a component that stays unhealthy still
    fails the test.
    """
    record = json.loads((install.REPO_ROOT / "shop" / "real" / "install-record.json").read_text(encoding="utf-8"))
    components = {entry["component"] for entry in record["monitoring"]}
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        deadline = time.monotonic() + 180.0
        while True:
            health = reader.health()
            if all(health.values()) or time.monotonic() >= deadline:
                break
            time.sleep(10.0)
    finally:
        reader.stop()
    assert set(health) == components
    assert all(health.values()), f"the healthy shop's monitoring is not all healthy: {health}"
