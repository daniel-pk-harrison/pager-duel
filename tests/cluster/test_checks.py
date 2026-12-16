"""Docker-gated integration test: the check runner against the real stand-in on a kind cluster."""

import socket
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

from pager_duel import cluster
from pager_duel.checks import RoundResult, load_checks, run_round

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECKS_PATH = REPO_ROOT / "shop" / "standin" / "checks.json"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
NAMESPACE = "shop"
CHECK_NAMES = [
    "home",
    "catalog-api",
    "product-detail",
    "product-detail-second",
    "add-to-cart",
    "view-cart",
    "cart-persistence",
    "checkout",
    "checkout-again",
    "health",
]
CHECKOUT_NAMES = ["checkout", "checkout-again"]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _kubectl(*args: str, timeout_s: int = 300) -> None:
    """One kubectl call against the test cluster; a failure surfaces with its output."""
    result = subprocess.run(
        ["kubectl", "--kubeconfig", str(KUBECONFIG), "-n", NAMESPACE, *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout_s,
    )
    if result.returncode != 0:
        raise RuntimeError(f"kubectl {' '.join(args)} failed with {result.returncode}:\n{result.stderr.strip()}")


def _set_fail_checkout(value: str) -> None:
    """Set the pinned fault env on the frontend deployment and wait for the rollout.

    The rollout replaces the pods, so any port-forward started before it dies;
    callers must open a fresh forward afterwards.
    """
    _kubectl("set", "env", "deployment/frontend", f"STANDIN_FAIL_CHECKOUT={value}")
    _kubectl("rollout", "status", "deployment/frontend", "--timeout=180s")


@contextmanager
def _frontend_forward() -> Generator[str]:
    """Port-forward svc/frontend to a free loopback port for the life of the block."""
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
        yield f"http://127.0.0.1:{port}"
    finally:
        forward.terminate()
        try:
            forward.wait(timeout=10)
        except subprocess.TimeoutExpired:
            # A stuck port-forward must not mask the test's own failure.
            forward.kill()
            forward.wait(timeout=10)


def _wait_for_round(base_url: str, timeout_s: float = 120.0, *, clean: bool = True) -> RoundResult:
    """Poll the real runner until the frontend serves the round being waited for.

    clean=True waits for a whole round to pass. clean=False waits for the
    pinned fault's exact signature — only the checkout pair failing — so a
    transient blip on any other check cannot end the wait and fail the
    assertion downstream. A fresh pod or forward needs a moment either way.
    """
    checks = load_checks(CHECKS_PATH)
    deadline = time.monotonic() + timeout_s
    while True:
        result = run_round(base_url, checks)
        if clean:
            ready = not result.failed
        else:
            reachable = not any(problem.startswith("connection error") for problem in result.observed.values())
            ready = reachable and result.failed == CHECKOUT_NAMES
        if ready:
            return result
        if time.monotonic() >= deadline:
            raise RuntimeError(f"the frontend at {base_url} never served the expected round")
        time.sleep(1.0)


def test_all_ten_checks_pass_against_the_stand_in(test_cluster: None) -> None:
    cluster.install_stand_in(KUBECONFIG, NAMESPACE)
    cluster.wait_ready(KUBECONFIG, NAMESPACE, timeout_s=180)
    with _frontend_forward() as base_url:
        result = _wait_for_round(base_url, clean=True)
    assert result.passed == CHECK_NAMES
    assert result.failed == []
    assert result.observed == {}


def test_the_pinned_fault_fails_exactly_the_checkout_checks(test_cluster: None) -> None:
    _set_fail_checkout("true")
    try:
        # A fresh forward: the rollout that applied the fault replaced the pods.
        with _frontend_forward() as base_url:
            result = _wait_for_round(base_url, clean=False)
        assert result.failed == CHECKOUT_NAMES
        assert result.passed == [name for name in CHECK_NAMES if name not in CHECKOUT_NAMES]
        assert set(result.observed) == set(CHECKOUT_NAMES)
        assert all("503" in text for text in result.observed.values())
    finally:
        _set_fail_checkout("false")
