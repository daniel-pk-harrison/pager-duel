"""The CLI surface without a cluster: parsing, defaults and the probe-breaker refusals."""

import socket
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from mcp.server import Server

from pager_duel import cli, match
from pager_duel.checks import Check, Expect
from pager_duel.ledger import BudgetLedger
from pager_duel.models import KNOWN_MODELS, ModelAdapter, ModelCallError
from pager_duel.recording import append_event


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


def test_probe_breaker_refuses_a_hosted_model_and_points_at_match() -> None:
    for hosted in ("claude-opus-5-5", "claude-sonnet-5-5"):
        with pytest.raises(SystemExit, match="plays the shared local server only"):
            cli.require_local_model(hosted)


def test_probe_breaker_refuses_a_model_only_match_plays() -> None:
    with pytest.raises(SystemExit, match="plays in `match`, not the probe"):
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
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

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
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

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
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", capture_match)
    assert cli.main(["match", "--on-call", "qwen4-35b", "--keep"]) == 0
    assert len(plans) == 1
    assert plans[0].break_name is None
    assert plans[0].breaker_model == cli.LOCAL_MODEL

    # The factory cmd_match chose is the free one: it builds the real breaker and on-call agents.
    server: Server[object] = Server("test")
    assert isinstance(factories[0]("breaker", cli.LOCAL_MODEL, server, ""), cli.BreakerAgent)
    assert isinstance(factories[0]("oncall", cli.LOCAL_MODEL, server, "the alert"), cli.OncallAgent)


def test_the_breaker_agent_gets_the_seeded_fingerprints_and_the_plan_limits(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The factory cmd_match hands play_match seeds the BreakerAgent with the plan's
    fingerprints_seen and its step and wall-clock limits — pinned through a real --seen run,
    where the seeded set is non-default and the validation of the file runs for real."""
    recording = tmp_path / "seen.jsonl"
    append_event(recording, {"type": "match", "break": "free", "requested_breaker_model": cli.LOCAL_MODEL})
    append_event(
        recording,
        {
            "type": "break",
            "break": "free",
            "repeats": False,
            "validation": {
                "passed": True,
                "rules": {
                    "checks_fail": True,
                    "no_self_heal": True,
                    "replay_same_failure": True,
                    "repair_heals": True,
                    "inside_shop": True,
                },
            },
            "diff": [
                {
                    "op": "update",
                    "kind": "Service",
                    "name": "frontend",
                    "fields": {"spec.ports.0.targetPort": [8000, 53117]},
                }
            ],
        },
    )

    monkeypatch.setattr(cli.cluster, "cluster_up", _noop)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _noop)
    monkeypatch.setattr(cli.cluster, "wait_ready", _noop)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _no_clients)
    monkeypatch.setattr(cli, "capture", _no_manifests)

    plans: list[match.MatchPlan] = []
    factories: list[match.AgentFactory] = []

    async def capture_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        plans.append(plan)
        factories.append(cast("match.AgentFactory", kwargs["agent_factory"]))
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", capture_match)

    recorded: list[dict[str, Any]] = []

    class RecordingBreaker(cli.BreakerAgent):
        """A BreakerAgent that records the seeded values it was built with."""

        def __init__(
            self,
            adapter: ModelAdapter,
            tools: Server[Any],
            *,
            fingerprints_seen: list[str],
            max_steps: int = 40,
            wall_clock_s: float = 1200.0,
            clock: Callable[[], float] = time.monotonic,
        ) -> None:
            recorded.append(
                {"fingerprints_seen": fingerprints_seen, "max_steps": max_steps, "wall_clock_s": wall_clock_s}
            )
            super().__init__(
                adapter,
                tools,
                fingerprints_seen=fingerprints_seen,
                max_steps=max_steps,
                wall_clock_s=wall_clock_s,
                clock=clock,
            )

    monkeypatch.setattr(cli, "BreakerAgent", RecordingBreaker)

    assert cli.main(["match", "--on-call", "qwen4-35b", "--seen", str(recording), "--keep"]) == 0
    assert len(plans) == 1
    assert plans[0].fingerprints_seen == {"misrouted-port:frontend"}

    # The factory the match was handed builds the breaker with the plan's own seeded values.
    server: Server[object] = Server("test")
    factories[0]("breaker", cli.LOCAL_MODEL, server, "")
    assert recorded == [
        {
            "fingerprints_seen": sorted(plans[0].fingerprints_seen),
            "max_steps": plans[0].breaker_max_steps,
            "wall_clock_s": plans[0].wall_clock_s,
        }
    ]


def _recorder(calls: list[tuple[str, ...]]) -> Callable[..., None]:
    def record(*args: str) -> None:
        calls.append(args)

    return record


def test_a_hosted_on_call_without_the_hosted_flag_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="--hosted"):
        cli.main(["match", "--break", "standin-wrong-port", "--on-call", "claude-opus-5-5"])
    assert calls == []


def test_a_hosted_side_without_a_cap_is_refused_before_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="--cap"):
        cli.main(["match", "--on-call", "claude-sonnet-5-5", "--hosted"])
    assert calls == []


@pytest.mark.parametrize("cap", ["0", "-5"], ids=["zero", "negative"])
def test_a_cap_that_is_not_positive_is_refused_before_the_cluster(monkeypatch: pytest.MonkeyPatch, cap: str) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="--cap"):
        cli.main(["match", "--on-call", "claude-sonnet-5-5", "--hosted", "--cap", cap])
    assert calls == []


@pytest.mark.parametrize(
    "cap_args",
    [["--cap", "inf"], ["--cap", "nan"], ["--cap=-inf"]],
    ids=["inf", "nan", "equals-inf"],
)
def test_a_non_finite_cap_is_refused_before_the_cluster(monkeypatch: pytest.MonkeyPatch, cap_args: list[str]) -> None:
    """An infinite cap would make the margin check never fire and a NaN stalls every comparison:
    all are refused like the zero and negative ones, before the ledger even exists.
    (`--cap -inf` written apart never reaches the gate — argparse errors with "expected one
    argument" — so the `=` form is what covers a negative infinite cap.)"""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))

    def _no_ledger(cap_usd: float) -> BudgetLedger:
        raise AssertionError(f"the {cap_args[-1]} cap should be refused before the ledger is opened")

    monkeypatch.setattr(cli, "_budget_ledger", _no_ledger)
    with pytest.raises(SystemExit, match="--cap"):
        cli.main(["match", "--on-call", "claude-sonnet-5-5", "--hosted", *cap_args])
    assert calls == []


def test_gpt_oss_needs_the_model_url_before_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="--model-url"):
        cli.main(["match", "--on-call", "gpt-oss-120b", "--keep"])
    assert calls == []


def test_an_unknown_model_name_lists_the_known_ones_before_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit) as raised:
        cli.main(["match", "--on-call", "claude-nobody-heard-of-it", "--keep"])
    message = str(raised.value)
    for name in KNOWN_MODELS:
        assert name in message
    assert calls == []


def test_breaker_model_with_break_names_both_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit) as raised:
        cli.main(
            [
                "match",
                "--break",
                "standin-wrong-port",
                "--on-call",
                "qwen4-35b",
                "--breaker-model",
                "claude-opus-5-5",
            ]
        )
    message = str(raised.value)
    assert "--breaker-model" in message
    assert "--break" in message
    assert calls == []


def _synthetic_keys() -> list[str]:
    """Stands in for the owner's key file: a synthetic key, never the real one."""
    return ["sk-ant-synthetic-cli-key"]


def _tmp_budget_ledger(tmp_path: Path) -> Callable[[float], BudgetLedger]:
    """A `_budget_ledger` replacement keeping the global spend ledger under the test's tmp_path."""

    def make(cap: float) -> BudgetLedger:
        return BudgetLedger(tmp_path / "budget.db", cap)

    return make


def test_a_reservation_the_cap_cannot_hold_exits_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    ledger = BudgetLedger(tmp_path / "budget.db", 400.0)
    ledger.commit(399.50, model="claude-sonnet-5-5")
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    with pytest.raises(SystemExit, match="reservation"):
        cli.main(["match", "--on-call", "claude-sonnet-5-5", "--hosted", "--cap", "400"])
    assert calls == []
    ledger.close()


class _TrackingLedger(BudgetLedger):
    """A `BudgetLedger` that records whether close() ran."""

    closed = False

    def close(self) -> None:
        self.closed = True
        super().close()


def _tracking_budget_ledger(tmp_path: Path, created: list[_TrackingLedger]) -> Callable[[float], BudgetLedger]:
    """A `_budget_ledger` replacement whose ledgers record whether close() ran."""

    def make(cap: float) -> BudgetLedger:
        ledger = _TrackingLedger(tmp_path / "budget.db", cap)
        created.append(ledger)
        return ledger

    return make


def test_a_break_script_that_cannot_be_read_closes_the_ledger(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    created: list[_TrackingLedger] = []
    monkeypatch.setattr(cli, "_budget_ledger", _tracking_budget_ledger(tmp_path, created))
    code = cli.main(
        [
            "match",
            "--break",
            "no-such-break-script",
            "--on-call",
            "claude-sonnet-5-5",
            "--hosted",
            "--cap",
            "400",
            "--keep",
        ]
    )
    assert code == 1
    assert calls == [], "a match that cannot load its break never builds a cluster"
    assert len(created) == 1
    assert created[0].closed is True


def test_an_invalid_cluster_name_is_refused_before_a_ledger_exists(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    created: list[_TrackingLedger] = []
    monkeypatch.setattr(cli, "_budget_ledger", _tracking_budget_ledger(tmp_path, created))
    with pytest.raises(SystemExit, match="not this project's cluster"):
        cli.main(
            [
                "match",
                "--break",
                "standin-wrong-port",
                "--on-call",
                "claude-sonnet-5-5",
                "--hosted",
                "--cap",
                "400",
                "--name",
                "my-cluster",
            ]
        )
    assert calls == []
    assert created == [], "a refused invocation must not create the spend ledger at all"


def test_all_keys_failed_surfaces_as_a_clean_error_before_any_verdict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Every hosted key failing stops the run with a clean error and exit 1: no traceback,
    no verdict, no silent skip of the match."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    monkeypatch.setattr(cli, "read_keys", lambda: ["sk-ant-synthetic-one"])

    async def every_key_failed(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        raise ModelCallError("every hosted key failed; the run stops with an error, never a silent skip")

    monkeypatch.setattr(cli.match, "play_match", every_key_failed)
    code = cli.main(
        [
            "match",
            "--break",
            "standin-wrong-port",
            "--on-call",
            "claude-sonnet-5-5",
            "--hosted",
            "--cap",
            "400",
            "--keep",
        ]
    )
    out = capsys.readouterr()
    assert code == 1
    assert "every hosted key failed" in out.err
    assert "verdict" not in out.out
    assert "recording:" not in out.out


def test_a_missing_key_file_is_a_clean_refusal_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A missing or empty key file is refused before cluster_up: no wasted cluster cycle, no traceback."""

    def never_up(name: str, kubeconfig: Path) -> None:
        pytest.fail("the cluster came up before the key file was read")

    def no_keys() -> list[str]:
        raise ValueError("No key file. The owner supplies the hosted-model keys, one per line.")

    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    monkeypatch.setattr(cli.cluster, "cluster_up", never_up)
    monkeypatch.setattr(cli, "read_keys", no_keys)
    code = cli.main(["match", "--on-call", "claude-sonnet-5-5", "--hosted", "--cap", "400", "--keep"])
    err = capsys.readouterr().err
    assert code == 1
    assert "error:" in err
    assert "No key file" in err


def test_the_spend_report_prints_the_committed_total_and_the_remaining(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Every hosted run reports its real cost and what is left: the committed total and the
    remaining, read from the ledger the run committed to."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    seeded = BudgetLedger(tmp_path / "budget.db", 400.0)
    seeded.commit(12.50, model="claude-sonnet-5-5")
    seeded.close()
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    monkeypatch.setattr(cli, "read_keys", lambda: ["sk-ant-synthetic-one"])

    async def stand_in_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", stand_in_match)
    code = cli.main(
        [
            "match",
            "--break",
            "standin-wrong-port",
            "--on-call",
            "claude-sonnet-5-5",
            "--hosted",
            "--cap",
            "400",
            "--keep",
        ]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "hosted spend committed: $12.50 of $400.00 cap" in out
    assert "$387.50 remaining" in out


def test_a_budget_stop_is_reported_without_a_verdict(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A match the budget stopped prints `stopped by budget`: no verdict line, ever."""
    _patch_match_lifecycle(monkeypatch, tmp_path)

    async def budget_stopped_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=True)

    monkeypatch.setattr(cli.match, "play_match", budget_stopped_match)
    code = cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"])
    out = capsys.readouterr().out
    assert code == 0
    assert "stopped by budget" in out
    assert "verdict" not in out


def test_a_hosted_on_call_reaches_the_match_with_its_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_match_lifecycle(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    monkeypatch.setattr(cli, "read_keys", _synthetic_keys)
    plans: list[match.MatchPlan] = []

    async def capture_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        plans.append(plan)
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", capture_match)
    code = cli.main(
        [
            "match",
            "--break",
            "standin-wrong-port",
            "--on-call",
            "claude-sonnet-5-5",
            "--hosted",
            "--cap",
            "400",
            "--keep",
        ]
    )
    assert code == 0
    assert len(plans) == 1
    assert plans[0].oncall_model == "claude-sonnet-5-5"


def test_a_hosted_breaker_model_reaches_a_free_match(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_match_lifecycle(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    monkeypatch.setattr(cli, "read_keys", _synthetic_keys)
    plans: list[match.MatchPlan] = []

    async def capture_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        plans.append(plan)
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", capture_match)
    code = cli.main(
        ["match", "--on-call", "qwen4-35b", "--breaker-model", "claude-opus-5-5", "--hosted", "--cap", "400", "--keep"]
    )
    assert code == 0
    assert len(plans) == 1
    assert plans[0].break_name is None
    assert plans[0].breaker_model == "claude-opus-5-5"


def test_both_factories_wire_the_oncall_limits(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Both factories build the on-call agent with the plan's step and wall-clock limits."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    recorded: list[dict[str, Any]] = []

    class RecordingOncall(cli.OncallAgent):
        """An OncallAgent that records the limits it was built with."""

        def __init__(
            self,
            adapter: ModelAdapter,
            tools: Server[Any],
            *,
            alert: str,
            max_steps: int = 60,
            wall_clock_s: float = 1200.0,
            clock: Callable[[], float] = time.monotonic,
        ) -> None:
            recorded.append({"max_steps": max_steps, "wall_clock_s": wall_clock_s})
            super().__init__(adapter, tools, alert=alert, max_steps=max_steps, wall_clock_s=wall_clock_s, clock=clock)

    monkeypatch.setattr(cli, "OncallAgent", RecordingOncall)
    plans: list[match.MatchPlan] = []
    factories: list[match.AgentFactory] = []

    async def capture_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        plans.append(plan)
        factories.append(cast("match.AgentFactory", kwargs["agent_factory"]))
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", capture_match)
    assert cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"]) == 0
    assert cli.main(["match", "--on-call", "qwen4-35b", "--keep"]) == 0
    assert len(plans) == 2

    server: Server[object] = Server("test")
    factories[0]("oncall", cli.LOCAL_MODEL, server, "the alert")
    factories[1]("oncall", cli.LOCAL_MODEL, server, "the alert")
    expected = [
        {"max_steps": plans[0].oncall_max_steps, "wall_clock_s": plans[0].wall_clock_s},
        {"max_steps": plans[1].oncall_max_steps, "wall_clock_s": plans[1].wall_clock_s},
    ]
    assert recorded == expected


def test_probe_refuses_a_hosted_model_before_touching_the_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    with pytest.raises(SystemExit, match="plays the shared local server only"):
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


def test_a_missing_seen_file_is_a_clean_error_before_the_cluster_exists(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """--seen is read and validated before cluster_up: a missing file is a clean error naming it,
    and no cluster is ever created for a match that cannot start."""
    missing = tmp_path / "no-such-recording.jsonl"

    def never_up(name: str, kubeconfig: Path) -> None:
        pytest.fail("the cluster came up before the --seen files were validated")

    monkeypatch.setattr(cli.cluster, "cluster_up", never_up)
    code = cli.main(["match", "--on-call", "qwen4-35b", "--seen", str(missing), "--keep"])
    err = capsys.readouterr().err
    assert code == 1
    assert "error:" in err
    assert str(missing) in err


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


class _DeploymentLister:
    """The one cluster call the replica regression surface makes."""

    def __init__(self, deployments: list[dict[str, Any]]) -> None:
        self._deployments = deployments

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        raise AssertionError("the regression surface reads the Deployment list only")

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        assert kind == "Deployment"
        assert namespace == cli.NAMESPACE
        return self._deployments

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        raise AssertionError("the regression surface writes nothing")

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None:
        raise AssertionError("the regression surface writes nothing")

    def delete(self, kind: str, namespace: str, name: str) -> None:
        raise AssertionError("the regression surface writes nothing")

    def restore(self, kind: str, namespace: str, name: str) -> None:
        raise AssertionError("the regression surface writes nothing")

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        raise AssertionError("the regression surface reads no logs")

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        raise AssertionError("the regression surface reads no events")


class _HealthReader:
    """The monitoring health reading the regression surface takes."""

    def __init__(self, health: dict[str, bool]) -> None:
        self._health = health

    def metrics(self, query: str) -> list[dict[str, Any]]:
        raise AssertionError("the regression surface reads health only")

    def traces(self, query: str) -> list[dict[str, Any]]:
        raise AssertionError("the regression surface reads health only")

    def logs(self, query: str) -> list[dict[str, Any]]:
        raise AssertionError("the regression surface reads health only")

    def health(self) -> dict[str, bool]:
        return self._health


def _deployment(name: str, wanted: int, ready: int) -> dict[str, Any]:
    return {"metadata": {"name": name}, "spec": {"replicas": wanted}, "status": {"readyReplicas": ready}}


def test_replica_regressions_name_each_unready_deployment() -> None:
    # Issue #53: every unready workload names itself, so one already-unhealthy
    # deployment cannot hide another deployment's regression behind one
    # aggregate flag.
    admin = _DeploymentLister(
        [_deployment("frontend", 1, 1), _deployment("adventure", 2, 1), _deployment("currency", 1, 0)]
    )
    assert cli.replica_regressions(admin) == ["workload-ready-replicas:adventure", "workload-ready-replicas:currency"]


def test_real_regressions_name_each_unhealthy_component() -> None:
    admin = _DeploymentLister([_deployment("frontend", 1, 1)])
    reader = _HealthReader(
        {"grafana": False, "otel-collector": True, "prometheus": True, "jaeger": False, "opensearch": True}
    )
    assert cli.real_regressions(admin, reader) == ["monitoring-health:grafana", "monitoring-health:jaeger"]
