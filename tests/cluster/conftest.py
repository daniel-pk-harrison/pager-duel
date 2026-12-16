"""Cluster tests create a real kind cluster.

On a cold CI runner the setup (image build, kind create, kind load, waiting
for readiness) runs for minutes, far past the project's global faulthandler
hang-kill timeout, and pytest would exit mid-setup with an opaque thread
dump. The per-test timer is cancelled for every test in this directory; the
fast suite keeps the project default.

The cluster and image fixtures live here, session-scoped, so every test
module in this directory reuses one cluster and one image build; the
teardown runs once, after the last module.
"""

import faulthandler
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from pager_duel import cluster

REPO_ROOT = Path(__file__).resolve().parents[2]
SHOP_DIR = REPO_ROOT / "shop" / "standin"
CLUSTER_NAME = "pager-duel-test"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"


def pytest_runtest_setup(item: pytest.Item) -> None:
    faulthandler.cancel_dump_traceback_later()


def _ok(*cmd: str) -> bool:
    try:
        result = subprocess.run([*cmd], check=False, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def _kind_clusters() -> set[str]:
    """The clusters kind knows about, by name."""
    result = subprocess.run(["kind", "get", "clusters"], capture_output=True, text=True, check=True, timeout=60)
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


@pytest.fixture(scope="session")
def tools() -> None:
    if not _ok("docker", "info"):
        pytest.skip("docker is not available")
    if shutil.which("kind") is None or shutil.which("kubectl") is None:
        pytest.skip("kind or kubectl is not installed")


@pytest.fixture(scope="session")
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


@pytest.fixture(scope="session")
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
