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
