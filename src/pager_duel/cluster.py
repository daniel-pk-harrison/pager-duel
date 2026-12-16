"""The kind cluster lifecycle, the stand-in shop install and the agent identity.

Every function names the kubeconfig it works against; nothing here reads the
machine's default context. All external commands run as argument arrays via
subprocess, never as shell strings.
"""

import json
import subprocess
import time
from pathlib import Path
from typing import Any

IMAGE = "pager-duel-standin:test"
REPO_ROOT = Path(__file__).resolve().parents[2]
MANIFESTS_PATH = REPO_ROOT / "shop" / "standin" / "manifests.yaml"
CATALOG_PATH = REPO_ROOT / "shop" / "standin" / "catalog.json"
NAMESPACE_PLACEHOLDER = "__NAMESPACE__"
CATALOG_PLACEHOLDER = "__CATALOG_BLOCK__"

# What the agent identity may do in the shop namespace (design sections 6,
# 10, 18): reads and the repair/break surface — workloads, services,
# ConfigMaps, NetworkPolicies, logs and scaling. Explicitly absent: secrets,
# pods/portforward, pods/exec, pods/attach and services/proxy, so no wildcard
# ever grants them.
AGENT_ROLE_RULES: list[dict[str, Any]] = [
    {
        "apiGroups": [""],
        "resources": ["pods", "services", "configmaps", "events", "replicationcontrollers"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {"apiGroups": [""], "resources": ["pods/log"], "verbs": ["get", "list"]},
    {
        "apiGroups": ["apps"],
        "resources": ["deployments", "replicasets", "daemonsets", "statefulsets"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {
        "apiGroups": ["apps"],
        "resources": ["deployments/scale", "replicasets/scale", "statefulsets/scale", "daemonsets/scale"],
        "verbs": ["get", "update", "patch"],
    },
    {
        "apiGroups": ["batch"],
        "resources": ["jobs", "cronjobs"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
    {
        "apiGroups": ["networking.k8s.io"],
        "resources": ["networkpolicies", "ingresses"],
        "verbs": ["get", "list", "watch", "create", "update", "patch", "delete"],
    },
]


def _run(cmd: list[str], *, stdin: str | None = None, timeout_s: int = 300) -> subprocess.CompletedProcess[str]:
    """Run one external command as an argument array; raise with its output when it fails."""
    try:
        return subprocess.run(
            cmd,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=True,
        )
    except subprocess.CalledProcessError as err:
        detail = (err.stderr or err.stdout or "<no output>").strip()
        raise RuntimeError(f"{' '.join(cmd)} failed with {err.returncode}:\n{detail}") from err


def _kind(*args: str, timeout_s: int = 300) -> str:
    return _run(["kind", *args], timeout_s=timeout_s).stdout


def _kubectl(kubeconfig: Path, *args: str, stdin: str | None = None, timeout_s: int = 120) -> str:
    return _run(["kubectl", "--kubeconfig", str(kubeconfig), *args], stdin=stdin, timeout_s=timeout_s).stdout


def _kind_clusters() -> set[str]:
    """The clusters kind knows about, by name."""
    return {line.strip() for line in _kind("get", "clusters").splitlines() if line.strip()}


def _cluster_name_from_kubeconfig(kubeconfig: Path) -> str:
    """The kind cluster a kubeconfig points at, from its context name."""
    context = _kubectl(kubeconfig, "config", "view", "-o", "jsonpath={.contexts[0].name}").strip()
    name = context.removeprefix("kind-")
    if not context.startswith("kind-") or name not in _kind_clusters():
        raise RuntimeError(f"{kubeconfig} does not point at a kind cluster (context {context!r})")
    return name


def cluster_up(name: str, kubeconfig: Path) -> None:
    """Create the kind cluster `name` and write its kubeconfig."""
    kubeconfig.parent.mkdir(parents=True, exist_ok=True)
    _kind(
        "create",
        "cluster",
        "--name",
        name,
        "--kubeconfig",
        str(kubeconfig),
        "--wait",
        "180s",
        timeout_s=1200,
    )


def cluster_down(name: str, kubeconfig: Path) -> None:
    """Delete the kind cluster `name` and its kubeconfig, if kind knows it.

    A cluster this code did not create is never deleted: `kind get clusters`
    is checked first, and an unknown name is a no-op.
    """
    if name not in _kind_clusters():
        return
    _kind("delete", "cluster", "--name", name, "--kubeconfig", str(kubeconfig), timeout_s=600)
    if kubeconfig.exists():
        kubeconfig.unlink()


def cluster_status(name: str, kubeconfig: Path) -> str:
    """Whether kind knows the cluster, and its nodes when it does."""
    if name not in _kind_clusters():
        return "missing"
    return _kubectl(kubeconfig, "get", "nodes")


def _render_manifests(namespace: str) -> str:
    """The stand-in manifests with the namespace and the catalog filled in."""
    catalog = json.dumps(json.loads(CATALOG_PATH.read_text(encoding="utf-8")), indent=2)
    catalog_block = "\n".join(f"    {line}" for line in catalog.splitlines())
    return (
        MANIFESTS_PATH.read_text(encoding="utf-8")
        .replace(NAMESPACE_PLACEHOLDER, namespace)
        # The token line already carries the block scalar's indentation.
        .replace(f"    {CATALOG_PLACEHOLDER}", catalog_block)
    )


def build_stand_in_image() -> None:
    """Build the stand-in shop image locally: kind can only load an image Docker already has.

    Rebuilds are near-instant on Docker's layer cache, so the install always
    builds rather than probing for an image that may be stale.
    """
    _run(["docker", "build", "-t", IMAGE, str(MANIFESTS_PATH.parent)], timeout_s=600)


def install_stand_in(kubeconfig: Path, namespace: str = "shop") -> None:
    """Resolve the cluster, build the stand-in image, load it, then apply the shop manifests."""
    name = _cluster_name_from_kubeconfig(kubeconfig)
    build_stand_in_image()
    _kind("load", "docker-image", "--name", name, IMAGE, timeout_s=900)
    _kubectl(kubeconfig, "apply", "-f", "-", stdin=_render_manifests(namespace))


def uninstall_stand_in(kubeconfig: Path, namespace: str) -> None:
    """Delete everything `install_stand_in` created, the namespace included."""
    _kubectl(kubeconfig, "delete", "-f", "-", "--ignore-not-found", stdin=_render_manifests(namespace))


def _wait_diagnostics(kubeconfig: Path, namespace: str) -> str:
    """A best-effort state dump for a timed-out wait: the pod list and recent events, or why they are unavailable."""
    parts: list[str] = []
    for args in (("get", "pods", "-o", "wide"), ("get", "events", "--sort-by=.metadata.creationTimestamp")):
        shown = " ".join(args)
        try:
            parts.append(f"$ kubectl {shown} -n {namespace}\n{_kubectl(kubeconfig, *args, timeout_s=60)}")
        except (RuntimeError, subprocess.SubprocessError, OSError) as err:
            parts.append(f"$ kubectl {shown} -n {namespace}\n<unavailable: {err}>")
    return "\n".join(parts)[:4000]


def _live_pod_names(kubeconfig: Path, namespace: str) -> list[str]:
    """The names of the namespace's pods that are not on their way out."""
    out = _kubectl(kubeconfig, "get", "pods", "-o", "json", "-n", namespace, timeout_s=60)
    items: list[dict[str, Any]] = json.loads(out).get("items", [])
    return [str(item["metadata"]["name"]) for item in items if item["metadata"].get("deletionTimestamp") is None]


def wait_ready(kubeconfig: Path, namespace: str, timeout_s: int) -> None:
    """Block until every live pod in the namespace is Ready, or raise on timeout.

    A pod on its way out — one carrying a deletionTimestamp — is not waited for:
    the referee's restarts leave old pods dying behind, a dying pod never turns
    Ready, and on a loaded node termination can outlast any deadline. Counting
    one could time out a namespace that is already healthy.

    Right after an apply the deployment controller has not created the pods yet,
    and there is nothing to wait for. That is not a failure either: retry until
    the deadline, which is what the timeout means here. A timeout raises with the
    pod list and recent events attached, so a failed run names its stuck pods
    instead of leaving the reason unseen.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        pods = _live_pod_names(kubeconfig, namespace)
        if pods:
            try:
                _kubectl(
                    kubeconfig,
                    "wait",
                    "--for=condition=Ready",
                    *(f"pod/{name}" for name in pods),
                    "-n",
                    namespace,
                    f"--timeout={timeout_s}s",
                    timeout_s=timeout_s + 60,
                )
                return
            except RuntimeError as err:
                if "timed out waiting" in str(err) or time.monotonic() >= deadline:
                    raise RuntimeError(f"{err}\n{_wait_diagnostics(kubeconfig, namespace)}") from err
                time.sleep(1.0)
        elif time.monotonic() >= deadline:
            raise RuntimeError(
                f"no live pod in namespace {namespace} within {timeout_s}s\n{_wait_diagnostics(kubeconfig, namespace)}"
            )
        else:
            time.sleep(1.0)


def agent_token(kubeconfig: Path, namespace: str, *, sa: str = "pager-duel-agent", lifetime_s: int = 3600) -> str:
    """Issue the agent identity's token, as an argument array; the lifetime covers the match."""
    return _kubectl(
        kubeconfig, "create", "token", sa, "-n", namespace, f"--duration={lifetime_s}s", timeout_s=60
    ).strip()


def teardown(kubeconfig: Path) -> None:
    """Delete the kind cluster the kubeconfig points at and the kubeconfig itself."""
    cluster_down(_cluster_name_from_kubeconfig(kubeconfig), kubeconfig)


def create_agent_rbac(kubeconfig: Path, namespace: str, sa: str = "pager-duel-agent") -> None:
    """The agent identity: one ServiceAccount and namespace-scoped Role.

    The Role lists resources explicitly — no wildcard — so the denied surface
    (secrets, pods/portforward, pods/exec, pods/attach, services/proxy) is
    denied by absence, enforced by the cluster and not by prompts.
    """
    manifest = {
        "apiVersion": "v1",
        "kind": "List",
        "items": [
            {
                "apiVersion": "v1",
                "kind": "ServiceAccount",
                "metadata": {"name": sa, "namespace": namespace},
            },
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "Role",
                "metadata": {"name": sa, "namespace": namespace},
                "rules": AGENT_ROLE_RULES,
            },
            {
                "apiVersion": "rbac.authorization.k8s.io/v1",
                "kind": "RoleBinding",
                "metadata": {"name": sa, "namespace": namespace},
                "roleRef": {"apiGroup": "rbac.authorization.k8s.io", "kind": "Role", "name": sa},
                "subjects": [{"kind": "ServiceAccount", "name": sa, "namespace": namespace}],
            },
        ],
    }
    _kubectl(kubeconfig, "apply", "-f", "-", stdin=json.dumps(manifest))
