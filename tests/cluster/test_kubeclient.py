"""The RBAC proof through the wired clients: CI's cluster job runs this against a live API server.

It is the one automated proof of design section 18's boundary — the agent client
carries the ServiceAccount's token and not the admin's certificate. A wiring
regression (the admin certificate leaking into the agent, or the wrong identity
issued) fails the test here, so no merge can drop the boundary silently.
The adapter's own behaviour is unit-tested in `tests/test_kubeclient.py`.
"""

import json
import subprocess
from pathlib import Path

from pager_duel import cluster, kubeclient

REPO_ROOT = Path(__file__).resolve().parents[2]
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
NAMESPACE = "pager-duel-match-test"


def _kubectl(*args: str, stdin: str | None = None, check: bool = True) -> str:
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), *args],
        input=stdin,
        capture_output=True,
        text=True,
        check=check,
        timeout=300,
    )
    return result.stdout


def test_mcp_client_authenticates_as_agent(test_cluster: None) -> None:
    """The agent client authenticates as the pager-duel-agent ServiceAccount: ConfigMaps allowed, Secrets denied.

    The admin control passes both, so the test fails if the wiring regresses.
    """
    try:
        _kubectl(
            "apply",
            "-f",
            "-",
            stdin=json.dumps({"apiVersion": "v1", "kind": "Namespace", "metadata": {"name": NAMESPACE}}),
        )
        cluster.create_agent_rbac(KUBECONFIG, NAMESPACE)
        admin, agent = kubeclient.build_clients(KUBECONFIG, NAMESPACE, lifetime_s=1800)

        def allowed(client: kubeclient.KubernetesClient, resource: str) -> bool:
            body = client.request(
                "POST",
                "/apis/authorization.k8s.io/v1/selfsubjectaccessreviews",
                body={
                    "apiVersion": "authorization.k8s.io/v1",
                    "kind": "SelfSubjectAccessReview",
                    "spec": {"resourceAttributes": {"namespace": NAMESPACE, "verb": "get", "resource": resource}},
                },
            )
            return bool(body["status"]["allowed"])

        assert allowed(agent, "configmaps") is True
        assert allowed(agent, "secrets") is False
        # The control: the admin identity passes both, so the denial above is the wiring, not the cluster.
        assert allowed(admin, "configmaps") is True
        assert allowed(admin, "secrets") is True
    finally:
        # The test's own cleanup discipline: its namespace goes even when the test failed.
        _kubectl("delete", "namespace", NAMESPACE, "--ignore-not-found", check=False)
