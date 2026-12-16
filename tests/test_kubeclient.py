"""The real Kubernetes client against a live API server.

The one test here needs a cluster: it proves the agent client authenticates as
the pager-duel-agent ServiceAccount. It skips unless the project's own kind
cluster is up, so the fast suite never needs Docker.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from pager_duel import cluster, kubeclient

REPO_ROOT = Path(__file__).resolve().parents[1]
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"


def _ok(*cmd: str) -> bool:
    try:
        result = subprocess.run([*cmd], check=False, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired, OSError:
        return False
    return result.returncode == 0


def _project_cluster_up() -> bool:
    """The project's own kind cluster with its kubeconfig, or False: this test needs a live API server."""
    if any(shutil.which(tool) is None for tool in ("docker", "kind", "kubectl")):
        return False
    return KUBECONFIG.exists() and _ok("kubectl", "--kubeconfig", str(KUBECONFIG), "get", "namespace", "default")


def test_mcp_client_authenticates_as_agent() -> None:
    """The agent client authenticates as the pager-duel-agent ServiceAccount: ConfigMaps allowed, Secrets denied.

    The admin client would pass both, so the test fails if the wiring regresses.
    It needs a live API server and skips without the project's kind cluster.
    """
    if not _project_cluster_up():
        pytest.skip("the project's kind cluster is not up; this test needs a live API server")
    namespace = "pager-duel-match-test"
    try:
        subprocess.run(
            ["kubectl", "--kubeconfig", str(KUBECONFIG), "apply", "-f", "-"],
            input=json.dumps({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": namespace}}),
            capture_output=True,
            check=True,
            text=True,
            timeout=60,
        )
        cluster.create_agent_rbac(KUBECONFIG, namespace)
        admin, agent = kubeclient.build_clients(KUBECONFIG, namespace, lifetime_s=1800)

        def allowed(client: kubeclient.KubernetesClient, resource: str) -> bool:
            body = client.request(
                "POST",
                "/apis/authorization.k8s.io/v1/selfsubjectaccessreviews",
                body={
                    "apiVersion": "authorization.k8s.io/v1",
                    "kind": "SelfSubjectAccessReview",
                    "spec": {"resourceAttributes": {"namespace": namespace, "verb": "get", "resource": resource}},
                },
            )
            return bool(body["status"]["allowed"])

        assert allowed(agent, "configmaps") is True
        assert allowed(agent, "secrets") is False
        # The control: the admin identity passes both, so the denial above is the wiring, not the cluster.
        assert allowed(admin, "configmaps") is True
        assert allowed(admin, "secrets") is True
    finally:
        subprocess.run(
            ["kubectl", "--kubeconfig", str(KUBECONFIG), "delete", "namespace", namespace, "--ignore-not-found"],
            capture_output=True,
            check=False,
            timeout=300,
        )
