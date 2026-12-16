"""The stand-in manifests: every container is bounded and runs as a non-root user.

A stand-in that can eat the node's memory or run as root makes the cluster
tests prove less than they claim; the pin here is cheap and fast.
"""

from pathlib import Path
from typing import Any, cast

import yaml

MANIFESTS = Path(__file__).resolve().parents[1] / "shop" / "standin" / "manifests.yaml"


def _deployments() -> list[dict[str, Any]]:
    docs = [doc for doc in yaml.safe_load_all(MANIFESTS.read_text("utf-8")) if doc]
    return cast("list[dict[str, Any]]", [doc for doc in docs if doc["kind"] == "Deployment"])


def test_every_deployment_exists() -> None:
    assert {d["metadata"]["name"] for d in _deployments()} == {"backend", "frontend"}


def test_every_container_declares_resource_requests_and_limits() -> None:
    for deployment in _deployments():
        spec = cast("dict[str, Any]", deployment["spec"])
        template = cast("dict[str, Any]", spec["template"])
        pod_spec = cast("dict[str, Any]", template["spec"])
        for container in cast("list[dict[str, Any]]", pod_spec["containers"]):
            resources = cast("dict[str, Any]", container.get("resources") or {})
            assert resources.get("requests"), f"{deployment['metadata']['name']}: no resource requests"
            assert resources.get("limits"), f"{deployment['metadata']['name']}: no resource limits"
            assert resources["limits"].get("memory"), f"{deployment['metadata']['name']}: no memory limit"


def test_every_pod_runs_non_root_without_privilege_escalation() -> None:
    for deployment in _deployments():
        name = deployment["metadata"]["name"]
        spec = cast("dict[str, Any]", deployment["spec"])
        template = cast("dict[str, Any]", spec["template"])
        pod_spec = cast("dict[str, Any]", template["spec"])
        security = cast("dict[str, Any]", pod_spec.get("securityContext") or {})
        assert security.get("runAsNonRoot") is True, f"{name}: pod does not run as a non-root user"
        for container in cast("list[dict[str, Any]]", pod_spec["containers"]):
            container_security = cast("dict[str, Any]", container.get("securityContext") or {})
            assert container_security.get("allowPrivilegeEscalation") is False, f"{name}: escalation allowed"
            assert container_security.get("readOnlyRootFilesystem") is True, f"{name}: writable root filesystem"
