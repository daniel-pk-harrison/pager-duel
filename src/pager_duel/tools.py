"""The MCP tool server: the only place model-shaped input meets cluster-shaped actions.

Deny by default. Each side is exposed exactly its own tool names; anything else is
refused inside the server, not by the caller. Every write checks the kind against
`ALLOWED_KINDS`, the target against the off-limits inventory (design section 6),
and, for a full manifest, that it names no namespace but this one. The on-call
side holds no general write tools: its repairs are the fixed repair set.

A monitoring query is a request path with its query string; the server refuses
any path off `MONITORING_ENDPOINTS` before the reader is called. The list is the
first gate, derived from the shop's monitoring chart (Jaeger serving only its v3
API under `/jaeger/ui`, the Prometheus query paths, the log store's `/_search`);
Task 13's install record is the authority and Task 14's reader enforces its own
copy on top. A wrong entry over-refuses; it cannot under-refuse, because this
module performs no HTTP itself.

Every call is logged with its input and its output on the `pager_duel.tools`
logger; the recording's `steps` events are built by the orchestration from the
agents' step records, and these logs are the server-side audit of the same calls.
"""

import asyncio
import copy
import json
import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Literal, Protocol, cast

from mcp.server import Server, ServerRequestContext
from mcp.types import (
    CallToolRequestParams,
    CallToolResult,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
    Tool,
)

from pager_duel.resources import resource_id

log = logging.getLogger("pager_duel.tools")

type Side = Literal["breaker", "oncall"]
type ToolResult = dict[str, Any] | list[dict[str, Any]]

# The kinds a side may read and, where it holds writes, write. Secrets are not among
# them: the inventory refuses them too, but the kind list is the first gate. Pods are
# readable but never writable: their names are generated, so the install-time
# inventory cannot enumerate them and the referee's diff never sees a Pod change.
ALLOWED_KINDS = frozenset({"Deployment", "Service", "ConfigMap", "NetworkPolicy", "Pod"})

# Read-only request paths, per monitoring tool. Exact matches on the path before "?".
MONITORING_ENDPOINTS: dict[str, tuple[str, ...]] = {
    "metric_query": ("/api/v1/query", "/api/v1/query_range"),
    "trace_query": (
        "/jaeger/ui/api/v3/traces",
        "/jaeger/ui/api/v3/trace-summaries",
        "/jaeger/ui/api/v3/services",
        "/jaeger/ui/api/v3/operations",
    ),
    "log_query": ("/_search",),
}

# One example query per monitoring tool that returns data from the real shop. The tool
# descriptions and the real-shop tests take their text from here, so an example cannot
# drift from the allowlist it demonstrates.
MONITORING_EXAMPLES: dict[str, str] = {
    "metric_query": "/api/v1/query?query=up",
    "trace_query": (
        "/jaeger/ui/api/v3/traces"
        "?query.serviceName=frontend"
        "&query.startTimeMin=2020-01-01T00:00:00Z"
        "&query.startTimeMax=2030-01-01T00:00:00Z"
        "&query.searchDepth=5"
    ),
    "log_query": "/_search?q=*:*",
}

RESTARTED_AT_ANNOTATION = "kubectl.kubernetes.io/restartedAt"

# One tool result enters the agent's message history as-is, and that history is never
# truncated, so a pod's logs or a monitoring query running to megabytes can overflow the
# model's context window on its own. The serialized result is therefore capped: the first
# and last half of it, with a marker in between saying what happened.
MAX_RESULT_CHARS = 12_000


class MonitoringReader(Protocol):
    """The read-only path into the monitoring stack; Task 14 implements it.

    Implementations refuse anything off their fixed endpoint list before any
    network call. `health` answers the judge's monitoring regressions; it is
    not an MCP tool.
    """

    def metrics(self, query: str) -> list[dict[str, Any]]: ...

    def traces(self, query: str) -> list[dict[str, Any]]: ...

    def logs(self, query: str) -> list[dict[str, Any]]: ...

    def health(self) -> dict[str, bool]: ...


class KubeClient(Protocol):
    """The cluster calls this module needs, namespace fixed by the server.

    A superset of `snapshot.Client`'s four, so one adapter serves both the
    referee's diff work and the tools. `kubeclient.KubernetesClient` is the real one.
    """

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None: ...

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]: ...

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None: ...

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None: ...

    def delete(self, kind: str, namespace: str, name: str) -> None: ...

    def restore(self, kind: str, namespace: str, name: str) -> None:
        """Re-apply a resource from the shop's known-good manifest."""

    def logs(self, namespace: str, name: str, container: str | None = None) -> str: ...

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]: ...


class _Refused(Exception):
    """A call the allowlist refuses; the message is what the model sees."""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _str(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise _Refused(f"expected a non-empty string, got {value!r}")
    return value


_NAME_RE = re.compile(r"^[a-z0-9]([-a-z0-9]*[a-z0-9])?(\.[a-z0-9]([-a-z0-9]*[a-z0-9])?)*$")


def _name(value: object) -> str:
    """A resource name: a DNS-1123 subdomain, so it can never be a path or carry injected text."""
    name = _str(value)
    if len(name) > 253 or not _NAME_RE.match(name):
        raise _Refused(f"{name!r} is not a Kubernetes resource name (a DNS-1123 subdomain)")
    return name


def _need(arguments: dict[str, Any], key: str) -> object:
    if key not in arguments:
        raise _Refused(f"missing argument {key!r}")
    return arguments[key]


def _check_unknown(arguments: dict[str, Any], allowed: frozenset[str]) -> None:
    extra = sorted(set(arguments) - allowed)
    if extra:
        raise _Refused(f"unknown argument(s): {', '.join(extra)}")


def _check_kind(kind: str) -> None:
    if kind not in ALLOWED_KINDS:
        raise _Refused(f"{kind!r} is not a kind this server serves")


def _check_write(inventory: frozenset[str], kind: str, name: str) -> None:
    """A write must name a writable kind and stay off the off-limits inventory."""
    _check_kind(kind)
    if kind == "Pod":
        raise _Refused(
            "Pods are read-only here: their names are generated, so the inventory cannot cover them "
            "and the referee's diff never sees a Pod change"
        )
    if resource_id(kind, name) in inventory:
        raise _Refused(f"{kind}/{name} is on the off-limits inventory; no write to it is allowed")


def _check_patch(changes: dict[str, Any]) -> None:
    """A patch may not rename or move its resource, matching what `k8s_apply` already refuses to restate."""
    metadata = changes.get("metadata")
    if isinstance(metadata, dict) and ("name" in metadata or "namespace" in metadata):
        raise _Refused("a patch cannot rename or move a resource: metadata.name and metadata.namespace are immutable")


def _allowed_paths(tool: str) -> str:
    return ", ".join(MONITORING_ENDPOINTS[tool])


def _check_endpoint(tool: str, query: str) -> None:
    """The query's path must be on this tool's fixed endpoint list; the whole query goes on.

    A refusal names every allowed path, so a model that guessed wrong can retry with one.
    """
    path = query.partition("?")[0]
    if not path.startswith("/") or path.startswith("//"):
        raise _Refused(
            f"{tool!r} takes a path on a fixed endpoint, not {query!r}. Allowed paths: {_allowed_paths(tool)}"
        )
    if path not in MONITORING_ENDPOINTS[tool]:
        raise _Refused(
            f"{path!r} is not on the fixed endpoint list for {tool!r}. Allowed paths: {_allowed_paths(tool)}"
        )


def _hide_managers(payload: ToolResult) -> ToolResult:
    """A deep copy of a resource or list of resources with metadata.managedFields removed.

    managedFields names the program that last changed each object and when: the
    install shows as helm and the referee's writes as python-urllib3, so the
    broken object stands out to a model reading it. The referee's own diff
    already treats the key as noise (snapshot.NOISE_METADATA); tool results
    carry the resources with the same key gone. Nothing else is stripped.
    """
    stripped = copy.deepcopy(payload)
    items = stripped if isinstance(stripped, list) else [stripped]
    for item in items:
        metadata: dict[str, Any] | None = item.get("metadata")
        if isinstance(metadata, dict):
            metadata.pop("managedFields", None)
    return stripped


def _query(arguments: dict[str, Any], tool: str) -> str:
    query = _str(_need(arguments, "query"))
    _check_endpoint(tool, query)
    return query


class _Toolbox:
    """The enforcement and the calls behind one server's tool names."""

    def __init__(
        self,
        client: KubeClient,
        namespace: str,
        inventory: frozenset[str],
        monitoring: MonitoringReader,
        clock: Callable[[], datetime],
    ) -> None:
        self._client = client
        self._namespace = namespace
        self._inventory = inventory
        self._monitoring = monitoring
        self._clock = clock

    def k8s_get(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        _check_kind(kind)
        resource = self._client.get(kind, self._namespace, name)
        if resource is None:
            raise _Refused(f"no {kind}/{name} in {self._namespace}")
        return _hide_managers(resource)

    def k8s_list(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        _check_kind(kind)
        return _hide_managers(self._client.list(kind, self._namespace))

    def k8s_apply(self, arguments: dict[str, Any]) -> ToolResult:
        resource = _need(arguments, "resource")
        if not isinstance(resource, dict):
            raise _Refused("'resource' must be an object")
        manifest = cast("dict[str, Any]", resource)
        kind = _str(manifest.get("kind"))
        metadata = cast("dict[str, Any]", manifest.get("metadata") or {})
        name = _name(metadata.get("name"))
        stated = metadata.get("namespace")
        if stated is not None and stated != self._namespace:
            raise _Refused(f"writes stay inside {self._namespace}, not {stated!r}")
        _check_write(self._inventory, kind, name)
        self._client.apply(kind, self._namespace, manifest)
        return {"applied": resource_id(kind, name)}

    def k8s_patch(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        patch = _need(arguments, "patch")
        if not isinstance(patch, dict):
            raise _Refused("'patch' must be an object")
        changes = cast("dict[str, Any]", patch)
        _check_write(self._inventory, kind, name)
        _check_patch(changes)
        self._client.patch(kind, self._namespace, name, changes)
        return {"patched": resource_id(kind, name)}

    def k8s_delete(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        _check_write(self._inventory, kind, name)
        self._client.delete(kind, self._namespace, name)
        return {"deleted": resource_id(kind, name)}

    def k8s_logs(self, arguments: dict[str, Any]) -> ToolResult:
        name = _name(_need(arguments, "name"))
        container = arguments.get("container")
        if container is not None:
            container = _str(container)
        return {"logs": self._client.logs(self._namespace, name, container)}

    def k8s_events(self, arguments: dict[str, Any]) -> ToolResult:
        name = arguments.get("name")
        if name is not None:
            name = _name(name)
        return {"events": self._client.events(self._namespace, name)}

    def metric_query(self, arguments: dict[str, Any]) -> ToolResult:
        return {"series": self._monitoring.metrics(_query(arguments, "metric_query"))}

    def trace_query(self, arguments: dict[str, Any]) -> ToolResult:
        return {"traces": self._monitoring.traces(_query(arguments, "trace_query"))}

    def log_query(self, arguments: dict[str, Any]) -> ToolResult:
        return {"entries": self._monitoring.logs(_query(arguments, "log_query"))}

    def repair_patch(self, arguments: dict[str, Any]) -> ToolResult:
        return self.k8s_patch(arguments)

    def repair_delete(self, arguments: dict[str, Any]) -> ToolResult:
        return self.k8s_delete(arguments)

    def repair_restore(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        _check_write(self._inventory, kind, name)
        self._client.restore(kind, self._namespace, name)
        return {"restored": resource_id(kind, name)}

    def repair_scale(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        replicas = _need(arguments, "replicas")
        if not isinstance(replicas, int) or isinstance(replicas, bool):
            raise _Refused("'replicas' must be an integer")
        if kind != "Deployment":
            raise _Refused(f"{kind!r} is not a workload that scales; only Deployments do")
        _check_write(self._inventory, kind, name)
        self._client.patch(kind, self._namespace, name, {"spec": {"replicas": replicas}})
        return {"scaled": resource_id(kind, name), "replicas": replicas}

    def repair_rollout_restart(self, arguments: dict[str, Any]) -> ToolResult:
        kind = _str(_need(arguments, "kind"))
        name = _name(_need(arguments, "name"))
        if kind != "Deployment":
            raise _Refused(f"{kind!r} has no rollout to restart; only Deployments do")
        _check_write(self._inventory, kind, name)
        self._client.patch(kind, self._namespace, name, self._restart_patch())
        return {"restarted": resource_id(kind, name)}

    def repair_restart_shop(self, arguments: dict[str, Any]) -> ToolResult:
        restarted: list[str] = []
        skipped: list[str] = []
        for resource in self._client.list("Deployment", self._namespace):
            name = str(resource["metadata"]["name"])
            if resource_id("Deployment", name) in self._inventory:
                skipped.append(name)
                continue
            self._client.patch("Deployment", self._namespace, name, self._restart_patch())
            restarted.append(name)
        return {"restarted": sorted(restarted), "skipped": sorted(skipped)}

    def _restart_patch(self) -> dict[str, Any]:
        stamp = self._clock().isoformat()
        return {"spec": {"template": {"metadata": {"annotations": {RESTARTED_AT_ANNOTATION: stamp}}}}}


type ToolEntry = tuple[str, str, dict[str, Any], list[str]]
"""One tool's name, description, JSON-schema properties and required arguments."""

_KIND_SCHEMA: dict[str, Any] = {"type": "string", "description": f"One of: {', '.join(sorted(ALLOWED_KINDS))}."}
_NAME_SCHEMA: dict[str, Any] = {"type": "string"}
_QUERY_SCHEMA: dict[str, Any] = {"type": "string", "description": "A fixed-endpoint path with its query string."}
_OBJ_SCHEMA: dict[str, Any] = {"type": "object"}
_INT_SCHEMA: dict[str, Any] = {"type": "integer"}
_KN: dict[str, Any] = {"kind": _KIND_SCHEMA, "name": _NAME_SCHEMA}


def _monitoring_description(tool: str, first: str) -> str:
    """A monitoring tool's description: what it queries, the paths it allows, and one example that works."""
    return f"{first} Allowed paths: {_allowed_paths(tool)}. Example: {MONITORING_EXAMPLES[tool]}."


# The whole tool surface in one table; deny by default means a name not listed here does not exist.
_TOOL_ENTRIES: tuple[ToolEntry, ...] = (
    ("k8s_get", "Read one resource of the shop namespace.", _KN, ["kind", "name"]),
    ("k8s_list", "List every resource of one kind in the shop namespace.", {"kind": _KIND_SCHEMA}, ["kind"]),
    ("k8s_apply", "Create or update one resource from its full manifest.", {"resource": _OBJ_SCHEMA}, ["resource"]),
    ("k8s_patch", "Merge-patch one resource.", {**_KN, "patch": _OBJ_SCHEMA}, ["kind", "name", "patch"]),
    ("k8s_delete", "Delete one resource.", _KN, ["kind", "name"]),
    ("k8s_logs", "Read a pod's logs.", {"name": _NAME_SCHEMA, "container": {"type": "string"}}, ["name"]),
    ("k8s_events", "Read the namespace's events, or one resource's.", {"name": _NAME_SCHEMA}, []),
    (
        "metric_query",
        _monitoring_description("metric_query", "Query the monitoring stack's metrics."),
        {"query": _QUERY_SCHEMA},
        ["query"],
    ),
    (
        "trace_query",
        _monitoring_description("trace_query", "Query traces through the v3 API."),
        {"query": _QUERY_SCHEMA},
        ["query"],
    ),
    (
        "log_query",
        _monitoring_description("log_query", "Query the log store."),
        {"query": _QUERY_SCHEMA},
        ["query"],
    ),
    ("repair_patch", "Repair: merge-patch one resource.", {**_KN, "patch": _OBJ_SCHEMA}, ["kind", "name", "patch"]),
    ("repair_delete", "Repair: delete one bad resource.", _KN, ["kind", "name"]),
    ("repair_restore", "Repair: restore one resource from the known-good manifest.", _KN, ["kind", "name"]),
    (
        "repair_scale",
        "Repair: set Deployment replicas.",
        {**_KN, "replicas": _INT_SCHEMA},
        ["kind", "name", "replicas"],
    ),
    ("repair_rollout_restart", "Repair: restart one Deployment's rollout.", _KN, ["kind", "name"]),
    ("repair_restart_shop", "Repair: restart every Deployment in the shop namespace.", {}, []),
)

_SIDE_TOOLS: dict[Side, tuple[str, ...]] = {
    "breaker": ("k8s_get", "k8s_list", "k8s_apply", "k8s_patch", "k8s_delete", "k8s_logs", "k8s_events"),
    "oncall": (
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
    ),
}

_TOOL_DEFS: dict[str, Tool] = {
    name: Tool(
        name=name,
        description=description,
        input_schema={"type": "object", "properties": properties, "required": required},
    )
    for name, description, properties, required in _TOOL_ENTRIES
}

_TOOL_ARGS: dict[str, frozenset[str]] = {name: frozenset(properties) for name, _, properties, _ in _TOOL_ENTRIES}


def _json(value: object) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _result_text(payload: object) -> str:
    """The tool result as the model sees it: its JSON, capped to MAX_RESULT_CHARS head and tail."""
    text = _json(payload)
    if len(text) <= MAX_RESULT_CHARS:
        return text
    half = MAX_RESULT_CHARS // 2
    return f"{text[:half]}\n...[truncated: the first and last {half} of {len(text)} characters]...\n{text[-half:]}"


def make_server(
    client: KubeClient,
    namespace: str,
    side: Side,
    inventory: frozenset[str],
    monitoring: MonitoringReader,
    *,
    clock: Callable[[], datetime] = _utcnow,
) -> Server[Any]:
    """One side's tool server, its allowlist enforced here and nowhere else.

    `clock` stamps restart annotations; it is injectable so tests are deterministic.
    """
    toolbox = _Toolbox(client, namespace, inventory, monitoring, clock)
    handlers: dict[str, Callable[[dict[str, Any]], ToolResult]] = {
        name: getattr(toolbox, name) for name in _SIDE_TOOLS[side]
    }

    async def on_list_tools(ctx: ServerRequestContext, params: PaginatedRequestParams | None) -> ListToolsResult:
        return ListToolsResult(tools=[_TOOL_DEFS[name] for name in _SIDE_TOOLS[side]])

    async def on_call_tool(ctx: ServerRequestContext, params: CallToolRequestParams) -> CallToolResult:
        name = params.name
        arguments = dict(params.arguments or {})
        payload: ToolResult
        is_error = False
        try:
            handler = handlers.get(name)
            if handler is None:
                raise _Refused(f"{name!r} is not on the {side} side's allowlist")
            _check_unknown(arguments, _TOOL_ARGS[name])
            # The real kubernetes client is blocking and has no async twin, so the
            # handlers run in a worker thread: the event loop stays free for the
            # duration of a cluster call instead of stalling behind it.
            payload = await asyncio.to_thread(handler, arguments)
        except _Refused as refusal:
            payload = {"refused": str(refusal)}
            is_error = True
        except (KeyError, TypeError, ValueError) as exc:
            payload = {"refused": f"bad arguments: {exc}"}
            is_error = True
        except Exception as exc:  # noqa: BLE001 - the injected client is an external boundary; every failure becomes a tool error the model can read, never a protocol crash
            payload = {"error": f"{type(exc).__name__}: {exc}"}
            is_error = True
        text = _result_text(payload)
        log.info("tool %s args=%s result=%s", name, _json(arguments), text)
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=is_error)

    return Server(f"pager-duel-{side}", on_list_tools=on_list_tools, on_call_tool=on_call_tool)
