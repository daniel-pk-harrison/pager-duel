"""The CLI surface without a cluster: parsing, defaults and the milestone-1 refusals."""

import socket
import subprocess
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import pytest
from mcp.server import Server

from pager_duel import cli, match
from pager_duel.checks import Check, Expect


def test_cluster_defaults() -> None:
    args = cli.build_parser().parse_args(["cluster", "up"])
    assert args.cluster_command == "up"
    assert args.kubeconfig == ".cluster/kubeconfig"
    assert args.name == "pager-duel"


def test_match_parses_its_arguments() -> None:
    args = cli.build_parser().parse_args(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"])
    assert args.break_name == "standin-wrong-port"
    assert args.on_call == "qwen4-35b"
    assert args.keep is True
    assert args.shop == "standin", "the stand-in-identical claim rests on --shop defaulting to standin"


def test_local_model_is_accepted() -> None:
    assert cli.require_local_model("qwen4-35b") == "qwen4-35b"


def test_hosted_model_is_refused_with_a_milestone_three_pointer() -> None:
    for hosted in ("claude-opus-5-5", "claude-sonnet-5-5"):
        with pytest.raises(SystemExit, match="milestone 3"):
            cli.require_local_model(hosted)


def test_a_model_milestone_one_does_not_know_is_refused() -> None:
    with pytest.raises(SystemExit, match="qwen4-35b"):
        cli.require_local_model("gpt-oss-120b")


def _noop(*_args: object, **_kwargs: object) -> None:
    return None


def _no_clients(*_args: object, **_kwargs: object) -> tuple[None, None]:
    return (None, None)


def _no_manifests(*_args: object, **_kwargs: object) -> dict[str, object]:
    return {}


def _patch_match_lifecycle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Patch everything cmd_match touches before play_match, so a test drives the wiring without a cluster."""
    (tmp_path / "standin-wrong-port.json").write_text("{}")
    monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
    monkeypatch.setattr(cli.match, "load_break", _noop)
    monkeypatch.setattr(cli.cluster, "cluster_up", _noop)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _noop)
    monkeypatch.setattr(cli.cluster, "wait_ready", _noop)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _no_clients)
    monkeypatch.setattr(cli, "capture", _no_manifests)


def test_the_stand_in_match_constructs_no_monitoring_reader(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Without --shop the match plays on the stand-in shop: the stub path, and no MonitoringReaderImpl is built."""
    _patch_match_lifecycle(monkeypatch, tmp_path)

    def no_reader(*args: object, **kwargs: object) -> None:
        pytest.fail("the stand-in path constructed a monitoring reader")

    async def stand_in_match(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None)

    monkeypatch.setattr(cli.monitoring, "MonitoringReaderImpl", no_reader)
    monkeypatch.setattr(cli.match, "play_match", stand_in_match)
    assert cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"]) == 0


def test_a_monitoring_cleanup_failure_is_reported_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A reader.stop() that raises (subprocess.TimeoutExpired) becomes an error line; the match's own outcome survives."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    inventory = tmp_path / "inventory.yaml"
    inventory.write_text("offLimits:\n  - Service/prometheus\n")

    class _StuckReader:
        def stop(self) -> None:
            raise subprocess.TimeoutExpired(cmd="kubectl port-forward", timeout=10)

    def stuck_reader(kubeconfig: Path, namespace: str) -> _StuckReader:
        return _StuckReader()

    async def failing_match(*args: object, **kwargs: object) -> SimpleNamespace:
        raise ValueError("the match failed on purpose")

    monkeypatch.setattr(cli, "INVENTORY_PATH", inventory)
    monkeypatch.setattr(cli.install, "install_real", _noop)
    monkeypatch.setattr(cli.monitoring, "MonitoringReaderImpl", stuck_reader)
    monkeypatch.setattr(cli.match, "play_match", failing_match)
    code = cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--shop", "real", "--keep"])
    err = capsys.readouterr().err
    assert code == 1
    assert "error: the match failed on purpose" in err
    assert "error: the monitoring reader did not stop cleanly" in err


@pytest.mark.parametrize(
    "contents",
    [
        "",
        "- ConfigMap/flagd-config\n",
        "other: 1\n",
        "offLimits: Service/prometheus\n",
        "offLimits:\n  - 5\n",
        "offLimits:\n  - no-slash\n",
    ],
    ids=["empty", "a-yaml-list", "no-offLimits-key", "offLimits-as-a-string", "a-non-string-entry", "a-bad-identity"],
)
def test_a_malformed_inventory_file_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path, contents: str
) -> None:
    """A corrupted inventory is a clean error naming the file and the problem, never a traceback or a silent half-read."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    path = tmp_path / "inventory.yaml"
    path.write_text(contents)

    async def unexpected_match(*args: object, **kwargs: object) -> SimpleNamespace:
        raise AssertionError("the match started with a malformed inventory")

    monkeypatch.setattr(cli, "INVENTORY_PATH", path)
    monkeypatch.setattr(cli.install, "install_real", _noop)
    monkeypatch.setattr(cli.match, "play_match", unexpected_match)
    code = cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--shop", "real", "--keep"])
    err = capsys.readouterr().err
    assert code == 1
    assert "error:" in err
    assert str(path) in err


def test_the_committed_inventory_passes_the_matches_validation(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The committed real-shop inventory passes the strict validation: the real-path match starts."""
    _patch_match_lifecycle(monkeypatch, tmp_path)

    async def stand_in_match(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None)

    monkeypatch.setattr(cli.install, "install_real", _noop)
    monkeypatch.setattr(cli.match, "play_match", stand_in_match)
    code = cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--shop", "real", "--keep"])
    assert code == 0


def test_omitting_break_plays_a_free_match_with_the_local_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Omitting --break makes the breaker a model that invents its own break: no script load,
    breaker_model is the local model, and the factory handed to play_match builds the real
    BreakerAgent for the breaker and the OncallAgent for the on-call."""
    monkeypatch.setattr(cli.cluster, "cluster_up", _noop)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _noop)
    monkeypatch.setattr(cli.cluster, "wait_ready", _noop)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _no_clients)
    monkeypatch.setattr(cli, "capture", _no_manifests)

    def no_script_load(*args: object, **kwargs: object) -> None:
        pytest.fail("a free match loaded a break script")

    monkeypatch.setattr(cli.match, "load_break", no_script_load)

    plans: list[match.MatchPlan] = []
    factories: list[match.AgentFactory] = []

    async def capture_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        plans.append(plan)
        factories.append(cast("match.AgentFactory", kwargs["agent_factory"]))
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None)

    monkeypatch.setattr(cli.match, "play_match", capture_match)
    assert cli.main(["match", "--on-call", "qwen4-35b", "--keep"]) == 0
    assert len(plans) == 1
    assert plans[0].break_name is None
    assert plans[0].breaker_model == cli.LOCAL_MODEL

    # The factory cmd_match chose is the free one: it builds the real breaker and on-call agents.
    server: Server[object] = Server("test")
    assert isinstance(factories[0]("breaker", cli.LOCAL_MODEL, server, ""), cli.BreakerAgent)
    assert isinstance(factories[0]("oncall", cli.LOCAL_MODEL, server, "the alert"), cli.OncallAgent)


def _recorder(calls: list[tuple[str, ...]]) -> Callable[..., None]:
    def record(*args: str) -> None:
        calls.append(args)

    return record


def test_match_refuses_a_hosted_model_before_touching_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="milestone 3"):
        cli.main(["match", "--break", "standin-wrong-port", "--on-call", "claude-opus-5-5"])
    assert calls == []


def test_probe_refuses_a_hosted_model_before_touching_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="milestone 3"):
        cli.main(["probe-breaker", "--model", "claude-sonnet-5-5"])
    assert calls == []


def test_cluster_names_must_be_this_projects_own() -> None:
    assert cli.require_cluster_name("pager-duel") == "pager-duel"
    assert cli.require_cluster_name("pager-duel-debug") == "pager-duel-debug"
    with pytest.raises(SystemExit, match="pager-duel"):
        cli.require_cluster_name("my-cluster")


def test_no_command_exits_with_a_usage_message() -> None:
    with pytest.raises(SystemExit):
        cli.main([])


def test_a_typo_in_the_break_name_is_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    def noop(name: str, kubeconfig: Path) -> None:
        pass

    monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
    monkeypatch.setattr(cli.cluster, "cluster_down", noop)
    assert cli.main(["match", "--break", "does-not-exist", "--on-call", "qwen4-35b"]) == 1
    assert "error:" in capsys.readouterr().err


def test_match_tears_down_by_name_even_when_startup_is_interrupted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    downed: list[tuple[str, Path]] = []

    def interrupt(name: str, kubeconfig: Path) -> None:
        raise KeyboardInterrupt

    def record(name: str, kubeconfig: Path) -> None:
        downed.append((name, kubeconfig))

    monkeypatch.setattr(cli.cluster, "cluster_up", interrupt)
    monkeypatch.setattr(cli.cluster, "cluster_down", record)
    kubeconfig = tmp_path / "kubeconfig"
    with pytest.raises(KeyboardInterrupt):
        cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--kubeconfig", str(kubeconfig)])
    assert downed == [("pager-duel", kubeconfig)]


def test_a_round_fails_when_its_forward_dies_behind_a_stranger_listener(monkeypatch: pytest.MonkeyPatch) -> None:
    class _DeadForward:
        def poll(self) -> int:
            return 1

        def terminate(self) -> None:
            pass

        def wait(self, timeout: float | None = None) -> int:
            return 1

    check = Check(name="a", method="GET", path="/", body=None, expect=Expect(200, None, None))
    with socket.socket() as stranger:
        stranger.bind(("127.0.0.1", 0))
        stranger.listen(1)
        port = stranger.getsockname()[1]

        def dead_popen(*args: object, **kwargs: object) -> _DeadForward:
            return _DeadForward()

        def measured_through(base_url: str, checks: tuple[Check, ...]) -> cli.RoundResult:
            pytest.fail("the round measured through a stranger")

        monkeypatch.setattr(cli.subprocess, "Popen", dead_popen)
        monkeypatch.setattr(cli, "run_round", measured_through)
        runner = cli.service_forward_round(Path("k"), "shop", "frontend", 8000)
        result = runner(f"http://127.0.0.1:{port}", (check,))
    assert result.failed == ["a"]
    assert result.passed == []
