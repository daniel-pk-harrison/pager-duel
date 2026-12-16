"""The monitoring read path: the real `MonitoringReader` (design section 10).

A referee-started port-forward per monitoring service this reader queries —
Prometheus for metrics, the trace store through its v3 API only (the trial
found the older API missing in this chart), the log store for logs — a fixed
endpoint list derived from the installed components and recorded in the
install record, read-only verbs, and `stop()` ending every port-forward.

The reader never names a shop service: its endpoint list is the monitoring
stack's, exactly as `tools.MONITORING_ENDPOINTS` records it, and it enforces
its own copy before any network call — the MCP server's gate is the first
gate, not the only one. It sends GET only, so a non-read verb has no way in
through the protocol's path-with-query-string input; off-list paths, absolute
URLs and control characters are refused before a request is built.

`health()` answers the monitoring part of `referee.REGRESSION_SURFACES` for
the judge: one bool per monitoring component of the install record. A
component with a query tool is probed through its own forwarded endpoint, so
a store that is up but not answering counts as unhealthy; the components the
record gives no query surface (the collector and Grafana) are answered by
their workload's ready-replica count.
"""

import json
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, cast

import httpx

from pager_duel.install import MONITORING_COMPONENTS
from pager_duel.tools import MONITORING_ENDPOINTS

QUERY_TIMEOUT_S = 30.0
FORWARD_BIND_TIMEOUT_S = 20.0


class MonitoringRefused(ValueError):
    """A call this reader refuses before any network happens.

    A ValueError subclass so the MCP tool server reports it as a refusal, the
    way it reports bad arguments; the server's own endpoint gate fires first,
    so this is the reader's independent second gate.
    """


class Forward(Protocol):
    """A loopback endpoint into one monitoring service, held until stopped."""

    local_port: int

    def poll(self) -> int | None:
        """Whether the forward's process has exited, as `subprocess.Popen.poll` reports it."""
        ...

    def stop(self) -> None: ...


def _tool_services() -> dict[str, tuple[str, int]]:
    """The monitoring tool to its service and port, from the installed components (design section 6)."""
    services: dict[str, tuple[str, int]] = {}
    for component in MONITORING_COMPONENTS:
        tool, port = component["tool"], component["port"]
        if tool is not None and port is not None:
            services[tool] = (component["services"][0], port)
    return services


_TOOL_SERVICES = _tool_services()

# One probe per query tool, for health(): each path is picked from that tool's
# entry in tools.MONITORING_ENDPOINTS — the same fixed list the gate checks —
# with the smallest query string that proves the store is answering. The trace
# probe uses the services endpoint (index 2), the one that needs no parameters;
# the others take their tool's first endpoint. Picking from the list, rather
# than repeating path literals here, is what keeps probe and gate from drifting.
_HEALTH_PROBES: dict[str, str] = {
    "metric_query": f"{MONITORING_ENDPOINTS['metric_query'][0]}?query=up",
    "trace_query": MONITORING_ENDPOINTS["trace_query"][2],
    "log_query": f"{MONITORING_ENDPOINTS['log_query'][0]}?q=*:*",
}

# The four v3 endpoints each answer in their own envelope, and this is the
# reader's copy of what each one returns. A test pins this map to the same
# fixed list the gate checks, one key per endpoint, so an endpoint cannot join
# the list unhandled or be handled off-list.
_TRACE_ENVELOPES: dict[str, tuple[str, ...]] = {
    "/jaeger/ui/api/v3/traces": ("result", "resourceSpans"),
    "/jaeger/ui/api/v3/trace-summaries": ("summaries",),
    "/jaeger/ui/api/v3/services": ("services",),
    "/jaeger/ui/api/v3/operations": ("operations",),
}


def _check_query(tool: str, query: str) -> None:
    """The fixed-endpoint gate, this module's own copy.

    The path must match the list exactly, so no absolute URL, second path or
    encoded separator reaches the network; the whole query string goes on as
    the request target, control characters refused.
    """
    path = query.partition("?")[0]
    if path not in MONITORING_ENDPOINTS[tool]:
        raise MonitoringRefused(f"{path!r} is not on the fixed endpoint list for {tool!r}")
    if any(ord(char) < 0x20 or ord(char) == 0x7F for char in query):
        raise MonitoringRefused("a monitoring query carries no control characters")


class _KubectlForward:
    """One referee-started port-forward into a monitoring service, held until stopped."""

    def __init__(self, kubeconfig: Path, namespace: str, service: str, port: int) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.local_port: int = sock.getsockname()[1]
        self._process = subprocess.Popen(
            [
                "kubectl",
                "--kubeconfig",
                str(kubeconfig),
                "-n",
                namespace,
                "port-forward",
                f"svc/{service}",
                f"{self.local_port}:{port}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            deadline = time.monotonic() + FORWARD_BIND_TIMEOUT_S
            while time.monotonic() < deadline:
                if self._process.poll() is not None:
                    raise RuntimeError(f"the port-forward to {service} exited before it bound")
                try:
                    with socket.create_connection(("127.0.0.1", self.local_port), timeout=1.0):
                        return
                except OSError:
                    time.sleep(0.25)
            raise RuntimeError(f"the port-forward to {service} never came up")
        except RuntimeError:
            # The forward never made it into the reader's map, so stop() cannot reach it:
            # end the process here, or it outlives the failed call.
            self._process.terminate()
            raise

    def poll(self) -> int | None:
        return self._process.poll()

    def stop(self) -> None:
        self._process.terminate()
        try:
            self._process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait(timeout=10)


class MonitoringReaderImpl:
    """The `MonitoringReader` the match wires in for a real shop (design section 10).

    Port-forwards open lazily, one per monitoring service the reader first
    queries, and live until `stop()`. Queries serialize on one lock: the MCP
    server may call the tools from worker threads, and a monitoring stack this
    small is better served one query at a time.
    """

    def __init__(
        self, kubeconfig: Path, namespace: str, *, forward_factory: Callable[[str, int], Forward] | None = None
    ) -> None:
        self._kubeconfig = kubeconfig
        self._namespace = namespace
        self._forward_factory = forward_factory
        self._lock = threading.RLock()
        self._forwards: dict[str, Forward] = {}
        self._stopped = False

    def metrics(self, query: str) -> list[dict[str, Any]]:
        payload = self._query("metric_query", query)
        if payload.get("status") != "success":
            raise RuntimeError(f"Prometheus did not answer the query: {payload.get('status')!r}")
        return payload["data"]["result"]

    def traces(self, query: str) -> list[dict[str, Any]]:
        payload: Any = self._query("trace_query", query)
        for key in _TRACE_ENVELOPES[query.partition("?")[0]]:
            payload = payload[key]
        return payload

    def logs(self, query: str) -> list[dict[str, Any]]:
        return self._query("log_query", query)["hits"]["hits"]

    def health(self) -> dict[str, bool]:
        """One bool per monitoring component of the install record; it reports, it never raises."""
        with self._lock:
            return {
                component["component"]: self._component_healthy(component["tool"], component["workload"])
                for component in MONITORING_COMPONENTS
            }

    def stop(self) -> None:
        """End every port-forward this reader started; after it, the reader answers nothing.

        Every forward is attempted and the map cleared even if one stop() raises;
        the first failure is re-raised once the rest are done.
        """
        with self._lock:
            self._stopped = True
            first_failure: BaseException | None = None
            for forward in self._forwards.values():
                try:
                    forward.stop()
                except Exception as err:  # noqa: BLE001 - one stuck forward must not leak the rest
                    if first_failure is None:
                        first_failure = err
            self._forwards.clear()
            if first_failure is not None:
                raise first_failure

    def _query(self, tool: str, query: str) -> dict[str, Any]:
        """One read-only GET against a fixed endpoint, through the service's port-forward."""
        _check_query(tool, query)
        service, port = _TOOL_SERVICES[tool]
        with self._lock:
            if self._stopped:
                raise MonitoringRefused("the monitoring reader is stopped")
            forward = self._forward_for(service, port)
            response = httpx.get(f"http://127.0.0.1:{forward.local_port}{query}", timeout=QUERY_TIMEOUT_S)
        if response.status_code != 200:
            raise RuntimeError(f"the {tool} endpoint answered {response.status_code}: {query.partition('?')[0]!r}")
        return cast("dict[str, Any]", response.json())

    def _forward_for(self, service: str, port: int) -> Forward:
        existing = self._forwards.get(service)
        if existing is not None:
            if existing.poll() is None:
                return existing
            # The tunnel's process died after binding; evict it so the next call
            # establishes a fresh one, instead of failing on the dead tunnel forever.
            del self._forwards[service]
        if self._forward_factory is not None:
            forward = self._forward_factory(service, port)
        else:
            forward = _KubectlForward(self._kubeconfig, self._namespace, service, port)
        self._forwards[service] = forward
        return forward

    def _component_healthy(self, tool: str | None, workload: tuple[str, str]) -> bool:
        try:
            if tool is None:
                return self._workload_ready(*workload)
            self._query(tool, _HEALTH_PROBES[tool])
            return True
        except Exception:  # noqa: BLE001 - health reports the monitoring stack's state; an unreachable store is the answer, not a crash in the judge
            return False

    def _workload_ready(self, kind: str, name: str) -> bool:
        """Whether one monitoring workload has its wanted copies running, read through kubectl."""
        listing = subprocess.run(
            [
                "kubectl",
                "--kubeconfig",
                str(self._kubeconfig),
                "-n",
                self._namespace,
                "get",
                kind.lower(),
                name,
                "-o",
                "json",
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
        ).stdout
        resource = json.loads(listing)
        status = resource["status"]
        if kind == "DaemonSet":
            return status.get("numberReady", 0) == status.get("desiredNumberScheduled", 0)
        return status.get("readyReplicas", 0) == resource["spec"].get("replicas", 1)
