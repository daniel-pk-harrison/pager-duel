"""The real shop install: the OpenTelemetry demo chart, pinned, with the design's decisions baked in.

`install_real` runs the pinned Helm install into the single `shop` namespace,
waits for readiness, then writes the two data files the rest of the program
reads: `shop/real/inventory.yaml` (the off-limits inventory, design section 6)
and `shop/real/install-record.json` (every install decision with its evidence).
Both files are committed; a fresh install regenerates them identically, because
the chart's resource names are deterministic for the pinned release name. A
re-run on a used cluster differs: Helm's release secrets accumulate in the
namespace, so the inventory grows past the committed file.

The chart ships its monitoring stack and its fault switches beside the shop,
in the same namespace: the inventory is what keeps both agents off them, and
the install record is what later tasks feed into match events.

Every external command names the kubeconfig it works against and runs as an
argument array, never as a shell string.
"""

import json
import subprocess
from pathlib import Path
from typing import Any, TypedDict, cast

import yaml

from pager_duel import cluster
from pager_duel.referee import FLAGD_SURFACE
from pager_duel.resources import resource_id
from pager_duel.tools import MONITORING_ENDPOINTS

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_DIR = REPO_ROOT / "shop" / "real"
VALUES_PATH = REAL_DIR / "values.yaml"
INVENTORY_PATH = REAL_DIR / "inventory.yaml"
RECORD_PATH = REAL_DIR / "install-record.json"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"

CHART_REPO = "open-telemetry"
CHART_REPO_URL = "https://open-telemetry.github.io/opentelemetry-helm-charts"
CHART = "opentelemetry-demo"
CHART_VERSION = "0.43.1"
APP_VERSION = "3.2.0"
RELEASE = "otel-demo"
NAMESPACE = "shop"
READY_TIMEOUT_S = 1200


# The chart's monitoring components (design section 6): the stacks that sit
# beside the shop in the same namespace, off limits to both agents. The names
# are the chart's deterministic renderings for this release; `tool` names the
# MCP monitoring tool that may query the component, and its fixed endpoint
# list comes from tools.MONITORING_ENDPOINTS — the record cannot drift from
# the server because it is generated from it.
class _Component(TypedDict):
    """One chart monitoring component: its workload, its services, its ConfigMaps, its query tool."""

    component: str
    workload: tuple[str, str]
    services: tuple[str, ...]
    configMaps: tuple[str, ...]
    tool: str | None
    port: int | None


MONITORING_COMPONENTS: tuple[_Component, ...] = (
    {
        "component": "otel-collector",
        "workload": ("DaemonSet", "otel-collector-agent"),
        "services": ("otel-collector",),
        "configMaps": ("otel-collector-agent",),
        "tool": None,
        "port": None,
    },
    {
        "component": "prometheus",
        "workload": ("Deployment", "prometheus"),
        "services": ("prometheus",),
        "configMaps": ("prometheus",),
        "tool": "metric_query",
        "port": 9090,
    },
    {
        "component": "grafana",
        "workload": ("Deployment", "grafana"),
        "services": ("grafana",),
        "configMaps": (
            "grafana",
            "grafana-alerting",
            "grafana-config-dashboards",
            "grafana-dashboard-agent-services",
            "grafana-dashboard-apm-dashboard",
            "grafana-dashboard-demo-dashboard",
            "grafana-dashboard-events-by-name",
            "grafana-dashboard-exemplars-dashboard",
            "grafana-dashboard-linux-dashboard",
            "grafana-dashboard-nginx-metrics",
            "grafana-dashboard-opentelemetry-collector",
            "grafana-dashboard-postgresql-dashboard",
            "grafana-dashboard-self-observability",
            "grafana-dashboard-spanmetrics-dashboard",
            "grafana-dashboard-valkey-dashboard",
            "grafana-datasources",
            "grafana-sidecar-reload",
        ),
        "tool": None,
        "port": None,
    },
    {
        "component": "jaeger",
        "workload": ("Deployment", "jaeger"),
        "services": ("jaeger",),
        "configMaps": ("ui-config", "user-config"),
        "tool": "trace_query",
        "port": 16686,
    },
    {
        "component": "opensearch",
        "workload": ("StatefulSet", "opensearch"),
        "services": ("opensearch", "opensearch-headless"),
        "configMaps": ("opensearch-config",),
        "tool": "log_query",
        "port": 9200,
    },
)

# flagd stays installed (design section 6 fallback): the cart service evaluates
# a flag on every cart read, so the storefront needs flagd on the request path
# and the fault-switch surface is off limits rather than absent. The resources
# are the referee's own FLAGD_SURFACE, so inventory and refusal never drift.
FLAGD_EVIDENCE = (
    "kept enabled, not disabled (design section 6 fallback): with "
    "components.flagd.enabled=false every cart read blocked 8-15 s — the cart "
    "service evaluates the cartMetricCardinalityOverflow flag through its "
    "flagd provider before serving — so the customer checks could not pass "
    "inside the runner's 10 s deadline and the healthy-start proof failed; "
    "shipping's wait-for-flagd init container never finished either. With "
    "flagd installed, all ten checks pass and nothing crash-loops. Evidence: "
    "the 2026-12-16 install on cluster pager-duel-real."
)

# The workload that runs out of memory at its default limit, found by watching
# restarts on a fresh install at chart defaults (north star section 5).
OOM_WORKLOAD: tuple[str, str] = ("Deployment", "fraud-detection")
OOM_DEFAULT_LIMIT = "300Mi"
OOM_RAISED_LIMIT = "512Mi"
OOM_EVIDENCE = (
    "the default-limit pod was OOMKilled (exit 137): 7 restarts in ~17 "
    "minutes on a fresh install, each container dying ~4 s after start "
    "(Started 2026-12-16T05:59:22Z, Finished 05:59:26Z); Java with the "
    "OpenTelemetry javaagent and -Xmx180m needs more headroom than 300Mi "
    "allows. The raised limit ran with zero restarts over the verification "
    "window. Evidence: the 2026-12-16 install on cluster pager-duel-real."
)


def _run(cmd: list[str], *, timeout_s: int = 1800) -> str:
    """Run one external command as an argument array; raise with its output when it fails."""
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=True).stdout
    except subprocess.CalledProcessError as err:
        detail = (err.stderr or err.stdout or "<no output>").strip()
        raise RuntimeError(f"{' '.join(cmd)} failed with {err.returncode}:\n{detail}") from err


def _kubectl(kubeconfig: Path, *args: str, timeout_s: int = 120) -> str:
    return _run(["kubectl", "--kubeconfig", str(kubeconfig), "-n", NAMESPACE, *args], timeout_s=timeout_s)


def _static_inventory() -> list[str]:
    """The off-limits resources the chart renders with deterministic names."""
    entries: list[str] = list(FLAGD_SURFACE)
    for component in MONITORING_COMPONENTS:
        kind, name = component["workload"]
        entries.append(resource_id(kind, name))
        entries.extend(resource_id("Service", service) for service in component["services"])
        entries.extend(resource_id("ConfigMap", config_map) for config_map in component["configMaps"])
    return sorted(entries)


def _secret_names(kubeconfig: Path) -> list[str]:
    """Every Secret in the namespace, as inventory ids; the install record covers them all."""
    listed = _kubectl(kubeconfig, "get", "secrets", "-o", "jsonpath={.items[*].metadata.name}")
    return sorted(resource_id("Secret", name) for name in listed.split() if name)


def _record(inventory: list[str]) -> dict[str, Any]:
    """The install record: every design-section-6 decision, in the shape the match events read."""
    monitoring: list[dict[str, Any]] = []
    for component in MONITORING_COMPONENTS:
        tool = component["tool"]
        monitoring.append(
            {
                "component": component["component"],
                "workload": resource_id(*component["workload"]),
                "service": component["services"][0],
                "port": component["port"],
                "tool": tool,
                "endpoints": list(MONITORING_ENDPOINTS[tool]) if tool else [],
            }
        )
    return {
        "chart": f"{CHART_REPO}/{CHART}",
        "chartVersion": CHART_VERSION,
        "appVersion": APP_VERSION,
        "release": RELEASE,
        "namespace": NAMESPACE,
        "evidenceDate": "2026-12-16",
        "overrides": {
            "components.load-generator.enabled": False,
        },
        "flagd": {
            "enabled": True,
            "evidence": FLAGD_EVIDENCE,
            "resources": sorted(FLAGD_SURFACE),
        },
        "loadGenerator": {
            "enabled": False,
            "reason": "design section 6: the customer checks are the only customers, so one traffic source keeps failure signatures deterministic and leaves the shop's memory for the duel",
        },
        "oomWorkload": {
            "workload": resource_id(*OOM_WORKLOAD),
            "defaultLimit": OOM_DEFAULT_LIMIT,
            "raisedLimit": OOM_RAISED_LIMIT,
            "evidence": OOM_EVIDENCE,
        },
        "traceApi": "the trace store answers only its v3 API (north star section 5); every trace endpoint in the record is a /jaeger/ui/api/v3 path and nothing else",
        "monitoring": monitoring,
        "components": [
            {"kind": kind, "name": name} for kind, name in sorted(c["workload"] for c in MONITORING_COMPONENTS)
        ],
        "inventory": inventory,
        "values": "shop/real/values.yaml",
        "checks": "shop/real/checks.json",
    }


def _write_data_files(inventory: list[str]) -> None:
    """Write the two committed data files; a fresh install regenerates them identically."""
    REAL_DIR.mkdir(parents=True, exist_ok=True)
    INVENTORY_PATH.write_text(
        "# The off-limits inventory of the real shop (design section 6): the chart's monitoring\n"
        "# components — workloads, services and ConfigMaps — flagd (kept installed: the storefront\n"
        "# evaluates flags on the request path, so its resources are off limits), and every Secret\n"
        "# in the namespace.\n"
        "# Written by install_real from a fresh install of the pinned chart; committed as data.\n"
        "offLimits:\n" + "".join(f"  - {entry}\n" for entry in inventory),
        encoding="utf-8",
    )
    RECORD_PATH.write_text(json.dumps(_record(inventory), indent=2) + "\n", encoding="utf-8")


def install_real(kubeconfig: Path) -> None:
    """The pinned Helm install of the demo shop, then the two data files it proves.

    The install is `helm upgrade --install` of chart 0.43.1 with the repo's
    values.yaml — flagd kept and off limits, load generator off, the OOM
    workload's raised limit — into the single `shop` namespace, waited for
    readiness. The inventory and the install record are written from what the
    install proved, so the committed files describe a real cluster, not
    intentions.
    """
    _run(["helm", "repo", "add", CHART_REPO, CHART_REPO_URL], timeout_s=300)
    _run(
        [
            "helm",
            "upgrade",
            "--install",
            RELEASE,
            f"{CHART_REPO}/{CHART}",
            "--version",
            CHART_VERSION,
            "--kubeconfig",
            str(kubeconfig),
            "--namespace",
            NAMESPACE,
            "--create-namespace",
            "--values",
            str(VALUES_PATH),
            "--timeout",
            "20m",
        ]
    )
    cluster.wait_ready(kubeconfig, NAMESPACE, READY_TIMEOUT_S)
    _write_data_files(_static_inventory() + _secret_names(kubeconfig))
    # The data files are the install's output; read them back through the parser
    # the referee and the allowlist use, so a bad write fails here, not in a match.
    parsed = cast("dict[str, Any] | None", yaml.safe_load(INVENTORY_PATH.read_text("utf-8")))
    if not isinstance(parsed, dict) or not isinstance(parsed.get("offLimits"), list):
        raise ValueError(f"{INVENTORY_PATH} did not read back as an offLimits list")  # noqa: TRY004
