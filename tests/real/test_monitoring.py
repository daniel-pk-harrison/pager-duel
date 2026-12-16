"""The monitoring read path: the real reader against the installed stack, and against fakes where the cluster adds nothing.

The live tests follow this directory's contract (conftest.py): they skip
without PAGER_DUEL_REAL_SHOP=1 and Docker, and reuse the session's one
cluster and one install. The fake-based tests need neither and run in the
fast suite everywhere, so the reader's own refusal gates are proven in CI
too — the MCP server's endpoint gate is the first gate, not the only one.
"""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any

import pytest

from pager_duel import install, monitoring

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
    reader, forward = _fake_reader({"/jaeger/ui/api/v3/traces": {"data": [{"traceID": "abc"}]}})
    try:
        traces = reader.traces("/jaeger/ui/api/v3/traces?service=frontend&limit=5")
        with pytest.raises(monitoring.MonitoringRefused):
            reader.traces("/api/traces?service=frontend")
    finally:
        reader.stop()
    assert traces == [{"traceID": "abc"}]
    assert forward.requests == [("GET", "/jaeger/ui/api/v3/traces?service=frontend&limit=5")]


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


def test_health_reports_every_inventory_component(real_shop: None) -> None:
    """health() names every monitoring component of the install record, and a healthy shop is all-true."""
    record = json.loads((install.REPO_ROOT / "shop" / "real" / "install-record.json").read_text(encoding="utf-8"))
    components = {entry["component"] for entry in record["monitoring"]}
    reader = monitoring.MonitoringReaderImpl(install.KUBECONFIG, install.NAMESPACE)
    try:
        health = reader.health()
    finally:
        reader.stop()
    assert set(health) == components
    assert all(health.values()), f"the healthy shop's monitoring is not all healthy: {health}"
