"""The allowlisted MCP tool server against a fake Kubernetes client and a fake monitoring reader.

Every call goes through the real MCP protocol layer, in memory, so the allowlist is
tested where it is enforced: inside the server, deny by default.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

import pytest
from mcp import Client
from mcp.server import Server
from mcp.types import CallToolResult, TextContent

from pager_duel.tools import MAX_RESULT_CHARS, MONITORING_ENDPOINTS, MONITORING_EXAMPLES, make_server

NS = "shop"

INVENTORY = frozenset(
    {
        "Deployment/otel-collector",
        "ConfigMap/flagd-config",
        "Secret/shop-token",
    }
)

BREAKER_TOOLS = {"k8s_get", "k8s_list", "k8s_apply", "k8s_patch", "k8s_delete", "k8s_logs", "k8s_events"}

ONCALL_TOOLS = {
    "k8s_get",
    "k8s_list",
    "k8s_logs",
    "k8s_events",
    "metric_query",
    "trace_query",
    "log_query",
    "repair_patch",
    "repair_delete",
    "repair_restore",
    "repair_scale",
    "repair_rollout_restart",
    "repair_restart_shop",
}

RESTARTED_AT = "kubectl.kubernetes.io/restartedAt"

# What the real API answers with: the install was written by helm, the field
# later touched by the referee's python client. No tool result may carry
# either manager name.
MANAGED_FIELDS = [
    {"manager": "helm", "operation": "Update", "time": "2026-12-15T10:00:00Z"},
    {"manager": "python-urllib3", "operation": "Apply", "time": "2026-12-16T09:00:00Z"},
]


class FakeKubeClient:
    """Records every call and serves a tiny fixed world: two deployments and one service."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        self.calls.append(("get", kind, namespace, name))
        return {"kind": kind, "metadata": {"name": name, "namespace": namespace, "managedFields": MANAGED_FIELDS}}

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        self.calls.append(("list", kind, namespace))
        if kind == "Deployment":
            return [
                {
                    "kind": "Deployment",
                    "metadata": {"name": "frontend", "namespace": namespace, "managedFields": MANAGED_FIELDS},
                },
                {
                    "kind": "Deployment",
                    "metadata": {"name": "otel-collector", "namespace": namespace, "managedFields": MANAGED_FIELDS},
                },
            ]
        return []

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        self.calls.append(("apply", kind, namespace, resource))

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None:
        self.calls.append(("patch", kind, namespace, name, patch))

    def delete(self, kind: str, namespace: str, name: str) -> None:
        self.calls.append(("delete", kind, namespace, name))

    def restore(self, kind: str, namespace: str, name: str) -> None:
        self.calls.append(("restore", kind, namespace, name))

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        self.calls.append(("logs", namespace, name, container))
        return "line one\nline two\n"

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        self.calls.append(("events", namespace, name))
        return [{"reason": "Scheduled"}]


class FakeReader:
    """Records every call the server lets through; stands in for Task 14's implementation."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def metrics(self, query: str) -> list[dict[str, Any]]:
        self.calls.append(("metrics", query))
        return [{"metric": "up"}]

    def traces(self, query: str) -> list[dict[str, Any]]:
        self.calls.append(("traces", query))
        return [{"traceID": "abc"}]

    def logs(self, query: str) -> list[dict[str, Any]]:
        self.calls.append(("logs", query))
        return [{"message": "hello"}]

    def health(self) -> dict[str, bool]:
        self.calls.append(("health", ""))
        return {"prometheus": True, "jaeger": True}


async def _call(server: Server[Any], name: str, arguments: dict[str, Any]) -> CallToolResult:
    """One tool call through the real protocol layer, in memory."""
    async with Client(server) as client:
        return await client.call_tool(name, arguments)


async def _tool_names(server: Server[Any]) -> set[str]:
    async with Client(server) as client:
        listing = await client.list_tools()
    return {tool.name for tool in listing.tools}


async def _tool_descriptions(server: Server[Any]) -> dict[str, str]:
    async with Client(server) as client:
        listing = await client.list_tools()
    return {tool.name: tool.description or "" for tool in listing.tools}


def _fixed_clock() -> datetime:
    return datetime(2026, 12, 15, 12, 0, 0, tzinfo=UTC)


@pytest.mark.anyio
async def test_out_of_allowlist_is_refused() -> None:
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    # Secrets are not a readable kind at all.
    result = await _call(breaker, "k8s_get", {"kind": "Secret", "name": "shop-token"})
    assert result.is_error
    # A write aimed outside the namespace.
    result = await _call(
        breaker,
        "k8s_apply",
        {"resource": {"kind": "Deployment", "metadata": {"name": "evil", "namespace": "kube-system"}}},
    )
    assert result.is_error
    # A write to a monitoring workload named in the inventory.
    result = await _call(breaker, "k8s_patch", {"kind": "Deployment", "name": "otel-collector", "patch": {}})
    assert result.is_error
    # A tool this side does not hold.
    result = await _call(breaker, "k8s_exec", {"name": "frontend"})
    assert result.is_error
    # The on-call side holds no general write tools at all.
    oncall = make_server(client, NS, "oncall", INVENTORY, reader)
    result = await _call(oncall, "k8s_apply", {"resource": {"kind": "Deployment", "metadata": {"name": "frontend"}}})
    assert result.is_error
    # Nothing reached the cluster, and the exposed surface is exactly the fixed sets.
    assert client.calls == []
    assert await _tool_names(breaker) == BREAKER_TOOLS
    assert await _tool_names(oncall) == ONCALL_TOOLS


@pytest.mark.anyio
async def test_monitoring_endpoints_are_fixed_and_readonly() -> None:
    client = FakeKubeClient()
    reader = FakeReader()
    oncall = make_server(client, NS, "oncall", INVENTORY, reader)
    # Off-list paths, a removed legacy API path and an absolute URL are refused before the reader sees them.
    for query in (
        "/api/traces?service=frontend",
        "/jaeger/ui/api/v2/traces",
        "http://jaeger:16686/jaeger/ui/api/v3/traces",
    ):
        result = await _call(oncall, "trace_query", {"query": query})
        assert result.is_error
    # A write verb is not an argument any monitoring tool accepts.
    result = await _call(oncall, "metric_query", {"query": "/api/v1/query?query=up", "method": "POST"})
    assert result.is_error
    assert reader.calls == []
    # Fixed-list read endpoints go through, read-only.
    assert not (await _call(oncall, "metric_query", {"query": "/api/v1/query?query=up"})).is_error
    assert not (await _call(oncall, "trace_query", {"query": "/jaeger/ui/api/v3/traces?service=frontend"})).is_error
    assert not (await _call(oncall, "log_query", {"query": "/_search?q=error"})).is_error
    assert reader.calls == [
        ("metrics", "/api/v1/query?query=up"),
        ("traces", "/jaeger/ui/api/v3/traces?service=frontend"),
        ("logs", "/_search?q=error"),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("tool", ["metric_query", "trace_query", "log_query"])
async def test_endpoint_refusals_name_every_allowed_path(tool: str) -> None:
    """The milestone 1 on-call model guessed addresses and every query was refused; a refusal must name the allowed paths."""
    reader = FakeReader()
    oncall = make_server(FakeKubeClient(), NS, "oncall", INVENTORY, reader)
    # One query fails the fixed-endpoint gate itself, one the list; both refusals name every allowed path.
    for query in ("api/v3/traces", "/api/traces?service=frontend"):
        result = await _call(oncall, tool, {"query": query})
        assert result.is_error, query
        # An exact tail of the message the model sees, not a substring of the
        # payload: one allowed path hides inside another ("/api/v1/query" in
        # "/api/v1/query_range"), so a substring check can pass without the
        # list being there at all.
        allowed = "Allowed paths: " + ", ".join(MONITORING_ENDPOINTS[tool])
        assert json.loads(_text(result))["refused"].endswith(allowed), (tool, query)
    assert reader.calls == []


@pytest.mark.anyio
async def test_monitoring_descriptions_name_the_allowed_addresses() -> None:
    """The descriptions never said the query is a path or which paths are allowed; each now lists them and gives one working example."""
    oncall = make_server(FakeKubeClient(), NS, "oncall", INVENTORY, FakeReader())
    descriptions = await _tool_descriptions(oncall)
    for tool in MONITORING_EXAMPLES:
        # The exact tail — every allowed path in order, then the example. A
        # substring check could pass on the example alone: the log example
        # "/_search?q=*:*" contains its only allowed path.
        allowed = "Allowed paths: " + ", ".join(MONITORING_ENDPOINTS[tool])
        assert descriptions[tool].endswith(f"{allowed}. Example: {MONITORING_EXAMPLES[tool]}."), tool


@pytest.mark.anyio
async def test_every_model_gets_the_same_descriptions() -> None:
    """One table feeds both servers' listings, so the breaker and the on-call model never see different text for a tool they share."""
    breaker = await _tool_descriptions(make_server(FakeKubeClient(), NS, "breaker", INVENTORY, FakeReader()))
    oncall = await _tool_descriptions(make_server(FakeKubeClient(), NS, "oncall", INVENTORY, FakeReader()))
    shared = set(breaker) & set(oncall)
    assert shared, "the two sides share no tool at all"
    for name in shared:
        assert breaker[name] == oncall[name], name
    # The monitoring tools are the on-call side's alone, and their text is the one table's.
    for tool in MONITORING_EXAMPLES:
        assert tool not in breaker, tool
        assert tool in oncall, tool


@pytest.mark.anyio
async def test_tool_results_hide_who_changed_an_object() -> None:
    """managedFields names the program that last changed each object and when — helm for the
    install, python-urllib3 for the referee — so in the milestone 1 recording the broken
    object stood out at a glance. Tool results carry their resources with the whole key
    gone; events keep their content, because the owner keeps them."""
    client = FakeKubeClient()
    server = make_server(client, NS, "breaker", INVENTORY, FakeReader())
    # The fake really does carry the manager names, so the strip is what removes them.
    assert MANAGED_FIELDS
    got_text = _text(await _call(server, "k8s_get", {"kind": "Deployment", "name": "frontend"}))
    assert "managedFields" not in got_text
    assert "helm" not in got_text
    assert "python-urllib3" not in got_text
    assert json.loads(got_text)["metadata"]["name"] == "frontend"
    listed_text = _text(await _call(server, "k8s_list", {"kind": "Deployment"}))
    assert "managedFields" not in listed_text
    assert "helm" not in listed_text
    assert "python-urllib3" not in listed_text
    assert [item["metadata"]["name"] for item in json.loads(listed_text)] == ["frontend", "otel-collector"]
    # Events are events and stay: their content reaches the model untouched.
    events = json.loads(_text(await _call(server, "k8s_events", {})))
    assert events["events"] == [{"reason": "Scheduled"}]


@pytest.mark.anyio
async def test_every_call_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="pager_duel.tools")
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    oncall = make_server(client, NS, "oncall", INVENTORY, reader, clock=_fixed_clock)
    await _call(breaker, "k8s_get", {"kind": "Deployment", "name": "frontend"})
    await _call(breaker, "k8s_get", {"kind": "Secret", "name": "shop-token"})
    await _call(oncall, "k8s_exec", {})
    await _call(oncall, "metric_query", {"query": "/api/v1/query?query=up"})
    messages = [record.getMessage() for record in caplog.records]
    # The allowed call: one record carries its input (kind, name) and its output (the resource, with the namespace the input never stated).
    assert any(
        "k8s_get" in m and '"kind": "Deployment"' in m and '"name": "frontend"' in m and '"namespace": "shop"' in m
        for m in messages
    )
    # The refused call: its input and the refusal are both on the record.
    assert any("k8s_get" in m and '"kind": "Secret"' in m and "refused" in m for m in messages)
    # A tool name the side does not hold, and a monitoring call, are logged like every other call.
    assert any("k8s_exec" in m and "refused" in m for m in messages)
    assert any("metric_query" in m and "series" in m for m in messages)


@pytest.mark.anyio
async def test_inventory_writes_refused_for_both_sides() -> None:
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    oncall = make_server(client, NS, "oncall", INVENTORY, reader, clock=_fixed_clock)
    # Every breaker write to an inventory resource.
    breaker_cases: list[tuple[str, dict[str, Any]]] = [
        ("k8s_apply", {"resource": {"kind": "Deployment", "metadata": {"name": "otel-collector"}}}),
        ("k8s_patch", {"kind": "Deployment", "name": "otel-collector", "patch": {"spec": {"replicas": 0}}}),
        ("k8s_delete", {"kind": "Deployment", "name": "otel-collector"}),
        ("k8s_patch", {"kind": "ConfigMap", "name": "flagd-config", "patch": {"data": {"adFailure": "on"}}}),
    ]
    for name, arguments in breaker_cases:
        assert (await _call(breaker, name, arguments)).is_error, name
    # Every on-call repair action against an inventory resource.
    oncall_cases: list[tuple[str, dict[str, Any]]] = [
        ("repair_patch", {"kind": "Deployment", "name": "otel-collector", "patch": {}}),
        ("repair_delete", {"kind": "Deployment", "name": "otel-collector"}),
        ("repair_restore", {"kind": "Deployment", "name": "otel-collector"}),
        ("repair_scale", {"kind": "Deployment", "name": "otel-collector", "replicas": 1}),
        ("repair_rollout_restart", {"kind": "Deployment", "name": "otel-collector"}),
    ]
    for name, arguments in oncall_cases:
        assert (await _call(oncall, name, arguments)).is_error, name
    assert client.calls == []
    # Restarting the whole shop skips the inventory workloads and restarts the rest.
    assert not (await _call(oncall, "repair_restart_shop", {})).is_error
    restarted = [call for call in client.calls if call[0] == "patch"]
    assert [call[3] for call in restarted] == ["frontend"]
    assert RESTARTED_AT in restarted[0][4]["spec"]["template"]["metadata"]["annotations"]


@pytest.mark.anyio
async def test_shop_workloads_not_on_the_inventory_stay_writable() -> None:
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    oncall = make_server(client, NS, "oncall", INVENTORY, reader, clock=_fixed_clock)
    assert not (
        await _call(breaker, "k8s_apply", {"resource": {"kind": "Deployment", "metadata": {"name": "frontend"}}})
    ).is_error
    assert not (
        await _call(breaker, "k8s_patch", {"kind": "Service", "name": "frontend", "patch": {"spec": {"ports": []}}})
    ).is_error
    assert not (await _call(breaker, "k8s_delete", {"kind": "ConfigMap", "name": "catalog"})).is_error
    assert not (
        await _call(
            oncall, "repair_patch", {"kind": "Deployment", "name": "frontend", "patch": {"spec": {"replicas": 2}}}
        )
    ).is_error
    assert ("apply", "Deployment", NS, {"kind": "Deployment", "metadata": {"name": "frontend"}}) in client.calls
    assert ("patch", "Service", NS, "frontend", {"spec": {"ports": []}}) in client.calls
    assert ("delete", "ConfigMap", NS, "catalog") in client.calls
    assert ("patch", "Deployment", NS, "frontend", {"spec": {"replicas": 2}}) in client.calls


@pytest.mark.anyio
async def test_resource_names_are_dns_subdomains() -> None:
    """Names reach the client verbatim, so they must be Kubernetes names — never paths, never injected text."""
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    for name in ("frontend/../etc", "a\nb", "Upper", "frontend ", "-lead", "trail-", ""):
        result = await _call(breaker, "k8s_patch", {"kind": "Deployment", "name": name, "patch": {}})
        assert result.is_error, name
    result = await _call(breaker, "k8s_logs", {"name": "frontend/../etc"})
    assert result.is_error
    result = await _call(breaker, "k8s_apply", {"resource": {"kind": "ConfigMap", "metadata": {"name": "a b"}}})
    assert result.is_error
    # Optional arguments are type-checked like required ones.
    result = await _call(breaker, "k8s_logs", {"name": "frontend", "container": {"a": 1}})
    assert result.is_error
    result = await _call(breaker, "k8s_events", {"name": 5})
    assert result.is_error
    result = await _call(breaker, "k8s_events", {"name": "a b"})
    assert result.is_error
    # The optional name, absent, is still allowed; a valid name still goes through.
    assert not (await _call(breaker, "k8s_events", {})).is_error
    assert not (await _call(breaker, "k8s_logs", {"name": "frontend-abc"})).is_error
    assert [call[0] for call in client.calls] == ["events", "logs"]


@pytest.mark.anyio
async def test_patches_cannot_move_a_resource() -> None:
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    result = await _call(
        breaker, "k8s_patch", {"kind": "Deployment", "name": "frontend", "patch": {"metadata": {"namespace": "other"}}}
    )
    assert result.is_error
    result = await _call(
        breaker, "k8s_patch", {"kind": "Deployment", "name": "frontend", "patch": {"metadata": {"name": "other"}}}
    )
    assert result.is_error
    # A patch under spec.template.metadata is a restart stamp, not a move, and stays allowed.
    assert not (
        await _call(
            breaker,
            "k8s_patch",
            {
                "kind": "Deployment",
                "name": "frontend",
                "patch": {"spec": {"template": {"metadata": {"annotations": {}}}}},
            },
        )
    ).is_error
    assert client.calls == [
        ("patch", "Deployment", NS, "frontend", {"spec": {"template": {"metadata": {"annotations": {}}}}})
    ]


@pytest.mark.anyio
async def test_pods_are_readable_but_not_writable() -> None:
    """Pod names are generated, so the install-time inventory cannot cover them and the referee's diff never sees a Pod."""
    client = FakeKubeClient()
    reader = FakeReader()
    breaker = make_server(client, NS, "breaker", INVENTORY, reader)
    assert not (await _call(breaker, "k8s_get", {"kind": "Pod", "name": "frontend-abc"})).is_error
    assert not (await _call(breaker, "k8s_list", {"kind": "Pod"})).is_error
    assert (await _call(breaker, "k8s_delete", {"kind": "Pod", "name": "frontend-abc"})).is_error
    assert (await _call(breaker, "k8s_patch", {"kind": "Pod", "name": "frontend-abc", "patch": {}})).is_error
    assert (
        await _call(breaker, "k8s_apply", {"resource": {"kind": "Pod", "metadata": {"name": "frontend-abc"}}})
    ).is_error
    assert [call[0] for call in client.calls] == ["get", "list"]


class _VerboseClient(FakeKubeClient):
    """The failure this guards: a pod whose logs run to hundreds of kilobytes."""

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        self.calls.append(("logs", namespace, name, container))
        return "head\n" + "x" * 200_000 + "\ntail"


def _text(answered: CallToolResult) -> str:
    """The one text item a tool call answers with."""
    items = [item for item in answered.content if isinstance(item, TextContent)]
    assert len(items) == 1
    return items[0].text


@pytest.mark.anyio
async def test_a_huge_tool_result_is_capped_with_a_marker() -> None:
    """Every tool result enters the agent's message history as-is and the history is never
    truncated, so one megabyte-scale result alone can overflow the model's context window.
    The serialized result is therefore capped — first and last half, with a marker that says
    so — and a result under the cap passes through untouched."""
    server = make_server(_VerboseClient(), NS, "breaker", INVENTORY, FakeReader())
    text = _text(await _call(server, "k8s_logs", {"name": "frontend-abc"}))
    assert len(text) < MAX_RESULT_CHARS + 200
    assert "truncated" in text
    assert text.startswith('{"logs": "head')
    assert text.endswith('tail"}')

    small = make_server(FakeKubeClient(), NS, "breaker", INVENTORY, FakeReader())
    assert _text(await _call(small, "k8s_logs", {"name": "frontend-abc"})) == '{"logs": "line one\\nline two\\n"}'
