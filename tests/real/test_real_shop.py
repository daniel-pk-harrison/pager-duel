"""Docker-gated integration tests: the real demo shop, installed as the program installs it.

These run only with PAGER_DUEL_REAL_SHOP=1 on a machine with Docker (see
conftest.py). They prove the four things the design pins about the install:
a healthy start with all ten customer checks passing, flagd present and off
limits, no load generator, and an off-limits inventory that matches what is
in the cluster.
"""

import json
import socket
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from typing import Any, cast

import pytest
import yaml

from pager_duel import cluster, install
from pager_duel.checks import load_checks, run_round
from pager_duel.referee import FLAGD_SURFACE
from pager_duel.resources import parse_resource_id

CHECKS_PATH = install.REPO_ROOT / "shop" / "real" / "checks.json"
INVENTORY_PATH = install.REPO_ROOT / "shop" / "real" / "inventory.yaml"
NAMESPACE = install.NAMESPACE
FRONTEND_SERVICE = "frontend-proxy"
FRONTEND_PORT = 8080


def _kubectl(*args: str, timeout_s: int = 300) -> str:
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(install.KUBECONFIG), "-n", NAMESPACE, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_s,
    )
    if result.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed with {result.returncode}:\n{result.stderr.strip()}")
    return result.stdout


@contextmanager
def _frontend_forward() -> Generator[str]:
    """Port-forward the frontend proxy to a free loopback port for the life of the block."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    forward = subprocess.Popen(
        [
            "kubectl",
            "--kubeconfig",
            str(install.KUBECONFIG),
            "-n",
            NAMESPACE,
            "port-forward",
            f"svc/{FRONTEND_SERVICE}",
            f"{port}:{FRONTEND_PORT}",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=10)
        except subprocess.TimeoutExpired:
            forward.kill()
            forward.wait(timeout=10)


def _wait_for_checks(base_url: str, timeout_s: float = 600.0) -> tuple[list[str], dict[str, str]]:
    """Poll the real runner until a whole round passes; the first round after install needs warm-up."""
    checks = load_checks(CHECKS_PATH)
    deadline = time.monotonic() + timeout_s
    while True:
        result = run_round(base_url, checks)
        if not result.failed:
            return result.passed, result.observed
        if time.monotonic() >= deadline:
            pytest.fail(f"the shop never served a clean round: {result.observed}")
        time.sleep(2.0)


def test_real_shop_comes_up_healthy(real_shop: None) -> None:
    cluster.wait_ready(install.KUBECONFIG, NAMESPACE, timeout_s=900)
    listing = cast("dict[str, Any]", json.loads(_kubectl("get", "pods", "-o", "json")))
    pods = cast("list[dict[str, Any]]", listing["items"])
    assert pods, "the shop namespace holds no pods"
    crashing: list[str] = []
    for pod in pods:
        statuses = cast("list[dict[str, Any]]", pod["status"].get("containerStatuses", []))
        for state in statuses:
            outer = cast("dict[str, Any]", state.get("state") or {})
            inner = cast("dict[str, Any]", outer.get("waiting") or {})
            reason: str | None = cast("str | None", inner.get("reason"))
            # waiting.reason never carries OOMKilled — that is a terminated reason;
            # CrashLoopBackOff plus the restart count are the crash-loop signals.
            if state.get("restartCount", 0) > 3 or reason == "CrashLoopBackOff":
                crashing.append(
                    f"{pod['metadata']['name']}/{state['name']}: restarts={state.get('restartCount')} reason={reason}"
                )
    assert not crashing, f"workloads are crash-looping: {crashing}"
    with _frontend_forward() as base_url:
        passed, observed = _wait_for_checks(base_url)
    assert len(passed) == 10
    assert observed == {}


def test_flagd_present_and_off_limits(real_shop: None) -> None:
    """The storefront evaluates flags on the request path (design section 6
    fallback): flagd stays installed, and its resources are off limits."""
    deployments = _kubectl("get", "deployments", "-o", "jsonpath={.items[*].metadata.name}")
    configmaps = _kubectl("get", "configmaps", "-o", "jsonpath={.items[*].metadata.name}")
    assert "flagd" in deployments.split(), "the flagd deployment is missing although the storefront needs it"
    assert "flagd-config" in configmaps.split(), "the flagd-config ConfigMap is missing"
    inventory = set(_off_limits())
    missing = sorted(FLAGD_SURFACE - inventory)
    assert not missing, f"flagd resources are not off limits: {missing}"


def test_load_generator_absent(real_shop: None) -> None:
    deployments = _kubectl("get", "deployments", "-o", "jsonpath={.items[*].metadata.name}")
    assert "load-generator" not in deployments.split(), (
        "the load generator runs although matches need one traffic source"
    )


def _off_limits() -> list[str]:
    data = cast("dict[str, Any]", yaml.safe_load(INVENTORY_PATH.read_text("utf-8")))
    entries = cast("list[str]", data["offLimits"])
    return entries


def test_inventory_matches_the_install(real_shop: None) -> None:
    entries = _off_limits()
    assert entries
    missing = [entry for entry in entries if not _try_get(*parse_resource_id(entry))]
    assert not missing, f"inventory names resources the install did not create: {missing}"


def _try_get(kind: str, name: str) -> bool:
    """Whether one resource exists in the shop namespace."""
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(install.KUBECONFIG), "-n", NAMESPACE, "get", kind.lower(), name],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return result.returncode == 0


def test_install_record_and_inventory_agree(real_shop: None) -> None:
    """The committed data files describe what is actually in the cluster."""
    record = cast(
        "dict[str, Any]", json.loads((install.REPO_ROOT / "shop" / "real" / "install-record.json").read_text())
    )
    assert record["chartVersion"] == install.CHART_VERSION
    assert record["namespace"] == NAMESPACE
    assert sorted(_off_limits()) == sorted(record["inventory"])
