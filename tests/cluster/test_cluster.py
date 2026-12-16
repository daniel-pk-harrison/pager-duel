"""Docker-gated tests for the kind cluster lifecycle and the stand-in install."""

import http.client
import json
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pager_duel import cluster

REPO_ROOT = Path(__file__).resolve().parents[2]
SHOP_DIR = REPO_ROOT / "shop" / "standin"
CHECKS_PATH = SHOP_DIR / "checks.json"
CLUSTER_NAME = "pager-duel-test"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
NAMESPACE = "shop"

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None


def _ok(*cmd: str) -> bool:
    try:
        result = subprocess.run([*cmd], check=False, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def _kind_clusters() -> set[str]:
    result = subprocess.run(["kind", "get", "clusters"], capture_output=True, text=True, check=True, timeout=60)
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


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


@pytest.fixture(scope="session")
def tools() -> None:
    if not _ok("docker", "info"):
        pytest.skip("docker is not available")
    if shutil.which("kind") is None or shutil.which("kubectl") is None:
        pytest.skip("kind or kubectl is not installed")


@pytest.fixture(scope="module")
def image(tools: None) -> Iterator[None]:
    result = subprocess.run(
        ["docker", "build", "-t", cluster.IMAGE, str(SHOP_DIR)],
        check=False,
        capture_output=True,
        text=True,
        timeout=600,
    )
    if result.returncode != 0:
        # A CI failure with the build's output swallowed is undiagnosable.
        raise RuntimeError(f"docker build failed:\n{result.stderr}")
    yield
    subprocess.run(["docker", "rmi", cluster.IMAGE], check=False, capture_output=True)


@pytest.fixture(scope="module")
def test_cluster(image: None) -> Iterator[None]:
    # A crashed earlier run can leave the test cluster behind; the name is
    # reserved for tests, so clear it before creating a fresh one.
    if CLUSTER_NAME in _kind_clusters():
        cluster.cluster_down(CLUSTER_NAME, KUBECONFIG)
    cluster.cluster_up(CLUSTER_NAME, KUBECONFIG)
    try:
        yield
    finally:
        cluster.cluster_down(CLUSTER_NAME, KUBECONFIG)
        assert CLUSTER_NAME not in _kind_clusters(), "the test cluster survived teardown"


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
