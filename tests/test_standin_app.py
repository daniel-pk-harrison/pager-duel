"""Docker-gated tests for the stand-in shop image in shop/standin. No Kubernetes here."""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

type Json = dict[str, "Json"] | list["Json"] | str | int | float | bool | None

SHOP_DIR = Path(__file__).resolve().parents[1] / "shop" / "standin"
CHECKS_PATH = SHOP_DIR / "checks.json"
IMAGE = "pager-duel-standin:test"
NETWORK_PREFIX = "pager-duel-standin-test"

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


def _docker(*args: str) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=600, check=True)
    return result.stdout


def _docker_ok(*args: str) -> bool:
    result = subprocess.run(["docker", *args], check=False, capture_output=True, timeout=120)
    return result.returncode == 0


def _skip_without_docker() -> None:
    if not _docker_ok("info"):
        pytest.skip("docker is not available")


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _wait_ready(port: int, timeout_s: float = 120.0) -> None:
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
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"frontend on port {port} never became ready")


def _drive_checks(*, fail_checkout: bool) -> dict[str, str]:
    """Start one backend and one frontend, drive every check over fresh connections, stop everything."""
    network = f"{NETWORK_PREFIX}-{uuid.uuid4().hex[:8]}"
    backend_name = f"{NETWORK_PREFIX}-backend-{uuid.uuid4().hex[:8]}"
    frontend_name = f"{NETWORK_PREFIX}-frontend-{uuid.uuid4().hex[:8]}"
    frontend_port = _free_port()
    _docker("network", "create", network)
    try:
        _docker(
            "run",
            "-d",
            "--name",
            backend_name,
            "--network",
            network,
            "-e",
            "STANDIN_ROLE=backend",
            IMAGE,
        )
        fault_env = ["-e", "STANDIN_FAIL_CHECKOUT=true"] if fail_checkout else []
        _docker(
            "run",
            "-d",
            "--name",
            frontend_name,
            "--network",
            network,
            "-e",
            "STANDIN_ROLE=frontend",
            "-e",
            f"STANDIN_BACKEND_URL=http://{backend_name}:8000",
            *fault_env,
            "-p",
            f"127.0.0.1:{frontend_port}:8000",
            IMAGE,
        )
        _wait_ready(frontend_port)
        return _failed_checks(frontend_port)
    finally:
        for name in (backend_name, frontend_name):
            _docker_ok("stop", name)
            _docker_ok("rm", name)
        _docker_ok("network", "rm", network)


def _load_checks() -> list[dict[str, Any]]:
    return json.loads(CHECKS_PATH.read_text(encoding="utf-8"))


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
    failures: dict[str, str] = {}
    for check in _load_checks():
        problem = _run_check(port, check)
        if problem is not None:
            failures[check["name"]] = problem
    return failures


@pytest.fixture(scope="module")
def image() -> Iterator[None]:
    _skip_without_docker()
    _docker("build", "-t", IMAGE, str(SHOP_DIR))
    yield
    _docker_ok("rmi", IMAGE)


def test_checks_json_holds_the_ten_pinned_checks() -> None:
    checks = _load_checks()
    assert [check["name"] for check in checks] == CHECK_NAMES
    for check in checks:
        assert set(check) == {"name", "method", "path", "body", "expect"}
        assert set(check["expect"]) == {"status", "contains", "json_path"}


def test_missing_role_fails_fast() -> None:
    env = {key: value for key, value in os.environ.items() if key != "STANDIN_ROLE"}
    env["STANDIN_PORT"] = "0"
    try:
        result = subprocess.run(
            [sys.executable, str(SHOP_DIR / "server.py")],
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the server started with no STANDIN_ROLE; it must fail fast instead of defaulting to frontend")
    assert result.returncode != 0
    assert "STANDIN_ROLE" in result.stderr


def test_malformed_backend_url_fails_fast() -> None:
    env = {
        **{key: value for key, value in os.environ.items() if key != "STANDIN_BACKEND_URL"},
        "STANDIN_ROLE": "frontend",
        "STANDIN_BACKEND_URL": "not a url",
        "STANDIN_PORT": "0",
    }
    try:
        result = subprocess.run(
            [sys.executable, str(SHOP_DIR / "server.py")],
            env=env,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except subprocess.TimeoutExpired:
        pytest.fail("the server started with a malformed STANDIN_BACKEND_URL; it must fail fast")
    assert result.returncode != 0
    assert "STANDIN_BACKEND_URL" in result.stderr


def test_all_ten_checks_pass_against_the_app(image: None) -> None:
    assert _drive_checks(fail_checkout=False) == {}


def test_fail_checkout_flag_fails_only_checkout(image: None) -> None:
    assert set(_drive_checks(fail_checkout=True)) == {"checkout", "checkout-again"}
