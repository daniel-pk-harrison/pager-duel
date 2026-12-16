"""Fast unit tests for cluster.py: no Docker, no kind — every external command is faked."""

import subprocess
from pathlib import Path

import pytest

from pager_duel import cluster


def _fake_run(calls: list[list[str]], *, context: str = "kind-pager-duel") -> object:
    """A stand-in for cluster._run that records every command and answers the lookups install_stand_in makes."""

    def run(cmd: list[str], *, stdin: str | None = None, timeout_s: int = 300) -> subprocess.CompletedProcess[str]:
        calls.append(list(cmd))
        if "config" in cmd and "view" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout=context, stderr="")
        if cmd[:3] == ["kind", "get", "clusters"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="pager-duel\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    return run


def test_install_stand_in_builds_the_image_before_loading_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A cold machine has no stand-in image: the install builds it first, or kind load fails."""
    calls: list[list[str]] = []
    monkeypatch.setattr(cluster, "_run", _fake_run(calls))
    cluster.install_stand_in(tmp_path / "kubeconfig")
    built = [c for c in calls if c[:2] == ["docker", "build"]]
    loaded = [c for c in calls if c[:3] == ["kind", "load", "docker-image"]]
    assert len(built) == 1
    assert built[0] == ["docker", "build", "-t", cluster.IMAGE, str(cluster.MANIFESTS_PATH.parent)]
    assert len(loaded) == 1
    assert calls.index(built[0]) < calls.index(loaded[0])


def test_install_stand_in_resolves_the_cluster_before_building_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A foreign kubeconfig must fail before a cold build, not after minutes of waiting on it."""
    calls: list[list[str]] = []
    monkeypatch.setattr(cluster, "_run", _fake_run(calls, context="some-other-context"))
    with pytest.raises(RuntimeError):
        cluster.install_stand_in(tmp_path / "kubeconfig")
    assert not [c for c in calls if c[:2] == ["docker", "build"]]


def _wait_diagnostics_run(*, fail_diagnostics: bool) -> object:
    """A stand-in for cluster._run whose wait times out; the diagnostic lookups answer, or fail."""

    def run(cmd: list[str], *, stdin: str | None = None, timeout_s: int = 300) -> subprocess.CompletedProcess[str]:
        if "wait" in cmd:
            raise RuntimeError("kubectl wait failed with 1:\ntimed out waiting for the condition on pods/backend-x")
        if fail_diagnostics:
            raise RuntimeError("the api server is unreachable")
        if cmd[3:5] == ["get", "pods"]:
            return subprocess.CompletedProcess(cmd, 0, stdout="backend-x   0/1   CrashLoopBackOff   3   4m", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="Warning  Unhealthy  Readiness probe failed", stderr="")

    return run


def test_a_timed_out_wait_names_the_stuck_pods(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A timeout that says only "timed out" leaves a failed run blind: the error carries the pod state and recent events."""
    monkeypatch.setattr(cluster, "_run", _wait_diagnostics_run(fail_diagnostics=False))
    with pytest.raises(RuntimeError) as caught:
        cluster.wait_ready(tmp_path / "kubeconfig", "shop", timeout_s=1)
    message = str(caught.value)
    assert "timed out waiting" in message
    assert "CrashLoopBackOff" in message
    assert "Readiness probe failed" in message


def test_a_failed_diagnostic_never_masks_the_timeout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The dump is best-effort: when the lookups fail too, the original timeout still raises, marked unavailable."""
    monkeypatch.setattr(cluster, "_run", _wait_diagnostics_run(fail_diagnostics=True))
    with pytest.raises(RuntimeError, match="timed out waiting") as caught:
        cluster.wait_ready(tmp_path / "kubeconfig", "shop", timeout_s=1)
    assert "unavailable" in str(caught.value)
