"""Docker-gated tests for the kind cluster lifecycle and the stand-in install.

The cluster, image and tooling fixtures live in this directory's conftest,
session-scoped, so every cluster test module shares one cluster and one
image build.
"""

import http.client
import json
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from pager_duel import cluster

REPO_ROOT = Path(__file__).resolve().parents[2]
SHOP_DIR = REPO_ROOT / "shop" / "standin"
CHECKS_PATH = SHOP_DIR / "checks.json"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
NAMESPACE = "shop"

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _wait_for_port(port: int, timeout_s: float = 90.0) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
            conn.request("GET", "/healthz", headers={"Connection": "close"})
            response = conn.getresponse()
            response.read()
            conn.close()
            if response.status == 200:
                return
        except OSError, http.client.HTTPException:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"frontend on port {port} never became ready")


def _resolve_json_path(data: Json, path: str) -> Json:
    for part in path.split("."):
        if isinstance(data, list):
            data = data[int(part)]
        elif isinstance(data, dict):
            data = data[part]
        else:
            raise KeyError(part)
    return data


def _run_check(port: int, check: dict[str, Any]) -> str | None:
    """Drive one check over a fresh connection; None means it passed, else what went wrong."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        body = None if check["body"] is None else json.dumps(check["body"])
        headers = {"Connection": "close", "Content-Type": "application/json"}
        conn.request(check["method"], check["path"], body=body, headers=headers)
        response = conn.getresponse()
        text = response.read().decode("utf-8")
        expect = check["expect"]
        if response.status != expect["status"]:
            return f"status {response.status}, expected {expect['status']}"
        if expect["contains"] is not None and expect["contains"] not in text:
            return f"body does not contain {expect['contains']!r}"
        if expect["json_path"] is not None:
            try:
                _resolve_json_path(json.loads(text), expect["json_path"])
            except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as err:
                return f"json_path {expect['json_path']!r} missing: {err}"
        return None
    finally:
        conn.close()


def _failed_checks(port: int) -> dict[str, str]:
    checks = json.loads(CHECKS_PATH.read_text(encoding="utf-8"))
    failures: dict[str, str] = {}
    for check in checks:
        problem = _run_check(port, check)
        if problem is not None:
            failures[check["name"]] = problem
    return failures


def test_stand_in_comes_up_healthy_and_serves_checks(test_cluster: None) -> None:
    cluster.install_stand_in(KUBECONFIG, NAMESPACE)
    cluster.wait_ready(KUBECONFIG, NAMESPACE, timeout_s=180)
    port = _free_port()
    forward = subprocess.Popen(
        [
            "kubectl",
            "--kubeconfig",
            str(KUBECONFIG),
            "-n",
            NAMESPACE,
            "port-forward",
            "svc/frontend",
            f"{port}:8000",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_for_port(port)
        failures = _failed_checks(port)
        assert failures == {}, f"customer checks failed: {failures}"
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=10)
        except subprocess.TimeoutExpired:
            # A stuck port-forward must not mask the test's own failure.
            forward.kill()
            forward.wait(timeout=10)


def test_agent_rbac_denies_what_the_design_denies(test_cluster: None) -> None:
    cluster.create_agent_rbac(KUBECONFIG, NAMESPACE)
    agent = f"system:serviceaccount:{NAMESPACE}:pager-duel-agent"

    def allowed(verb: str, resource: str, subresource: str | None = None) -> str:
        # "pods/portforward" would be read as "the pod named portforward";
        # the subresource needs --subresource to be checked at all.
        cmd = [
            "kubectl",
            "--kubeconfig",
            str(KUBECONFIG),
            "auth",
            "can-i",
            "--as",
            agent,
            "-n",
            NAMESPACE,
            verb,
            resource,
        ]
        if subresource is not None:
            cmd += ["--subresource", subresource]
        result = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
        answer = result.stdout.strip()
        # can-i exits 1 when the answer is "no", which is expected here;
        # a real error shows up as something else on stdout.
        assert answer in {"yes", "no"}, f"kubectl auth can-i failed: {result.stderr.strip()}"
        return answer

    denied = [
        ("get", "secrets", None),
        ("create", "pods", "portforward"),
        ("create", "pods", "exec"),
        ("create", "pods", "attach"),
        ("create", "services", "proxy"),
    ]
    for verb, resource, subresource in denied:
        asked = f"{verb} {resource}" + (f"/{subresource}" if subresource else "")
        assert allowed(verb, resource, subresource) == "no", f"the agent identity may {asked}; the design forbids it"
    assert allowed("get", "configmaps") == "yes", "the agent identity cannot read ConfigMaps in the shop namespace"


def test_wait_ready_outlives_an_empty_namespace(test_cluster: None) -> None:
    """kubectl wait exits at once against a namespace with no pods; right after apply that is normal.

    The deployment controller creates pods asynchronously, so the wait that
    follows an install can meet an empty namespace, and kubectl refuses it
    with "no matching resources found" instead of waiting. CI run
    49746016781 failed exactly there. wait_ready must read the refusal as
    "pods not created yet" and keep waiting to its deadline, not fail the
    step right after the install.
    """
    namespace = "pager-duel-wait-race"
    subprocess.run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "create", "namespace", namespace],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    try:
        started = time.monotonic()
        with pytest.raises(RuntimeError, match="no matching resources found"):
            cluster.wait_ready(KUBECONFIG, namespace, timeout_s=5)
        elapsed = time.monotonic() - started
        assert elapsed >= 5.0, f"wait_ready gave up after {elapsed:.1f}s, before its 5s deadline"
    finally:
        subprocess.run(
            ["kubectl", "--kubeconfig", str(KUBECONFIG), "delete", "namespace", namespace, "--ignore-not-found"],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
