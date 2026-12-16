"""The real-shop tests run only on the owner's machine, by explicit opt-in.

CI's fast job runs `pytest --ignore=tests/cluster`, which collects this
directory, and GitHub runners have Docker — a Docker-only skip would trigger
a full chart install in CI. So every test here skips unless
`PAGER_DUEL_REAL_SHOP` is set in the environment, and also skips without
Docker even when the variable is set. These runs take minutes: the faulthandler
per-test timer is cancelled for the directory, as in tests/cluster.

The cluster and the install fixtures live here, session-scoped, so every test
module in this directory reuses one cluster and one install; teardown runs
once, after the last module.
"""

import faulthandler
import os
import shutil
import subprocess
from collections.abc import Iterator

import pytest

from pager_duel import cluster, install

OPT_IN = "PAGER_DUEL_REAL_SHOP"
CLUSTER_NAME = "pager-duel-real"
KUBECONFIG = install.REPO_ROOT / ".cluster" / "kubeconfig"


def pytest_runtest_setup(item: pytest.Item) -> None:
    faulthandler.cancel_dump_traceback_later()


def _ok(*cmd: str) -> bool:
    try:
        result = subprocess.run([*cmd], check=False, capture_output=True, timeout=120)
    except subprocess.TimeoutExpired, OSError:
        return False
    return result.returncode == 0


@pytest.fixture(scope="session")
def opted_in() -> None:
    if os.environ.get(OPT_IN) != "1":
        pytest.skip(f"set {OPT_IN}=1 to run the real-shop tests (they install the full chart)")
    if not _ok("docker", "info"):
        pytest.skip("docker is not available")
    if any(shutil.which(tool) is None for tool in ("kind", "kubectl", "helm")):
        pytest.skip("kind, kubectl or helm is not installed")


@pytest.fixture(scope="session")
def real_cluster(opted_in: None) -> Iterator[None]:
    existing = subprocess.run(["kind", "get", "clusters"], capture_output=True, text=True, check=True, timeout=60)
    if CLUSTER_NAME in {line.strip() for line in existing.stdout.splitlines() if line.strip()}:
        cluster.cluster_down(CLUSTER_NAME, KUBECONFIG)
    cluster.cluster_up(CLUSTER_NAME, KUBECONFIG)
    try:
        yield
    finally:
        cluster.cluster_down(CLUSTER_NAME, KUBECONFIG)
        listed = subprocess.run(["kind", "get", "clusters"], capture_output=True, text=True, check=True, timeout=60)
        assert CLUSTER_NAME not in listed.stdout.split(), "the real cluster survived teardown"


@pytest.fixture(scope="session")
def real_shop(real_cluster: None) -> None:
    """The chart installed exactly as `install_real` installs it; the repo's data files are the install's output."""
    install.install_real(KUBECONFIG)
