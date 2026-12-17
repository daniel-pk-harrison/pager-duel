"""The CLI surface without a cluster: parsing, defaults and the probe-breaker refusals."""

import hashlib
import json
import re
import socket
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from mcp.server import Server

from pager_duel import cli, match, results
from pager_duel.checks import Check, Expect
from pager_duel.ledger import BudgetLedger, RunLedger, break_key, match_key
from pager_duel.models import KNOWN_MODELS, ModelAdapter, ModelCallError, ModelIdentityError
from pager_duel.recording import append_event
from pager_duel.referee import Validation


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
    """Patch everything cmd_match touches before play_match, so a test drives the wiring without a cluster.
    The identity preflight is stubbed here: these tests drive the wiring, not the probe (the
    preflight's own tests below drive it against a fake model server)."""
    (tmp_path / "standin-wrong-port.json").write_text("{}")
    monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
    monkeypatch.setattr(cli.match, "load_break", _noop)
    monkeypatch.setattr(cli.cluster, "cluster_up", _noop)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _noop)
    monkeypatch.setattr(cli.cluster, "wait_ready", _noop)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _no_clients)
    monkeypatch.setattr(cli, "capture", _no_manifests)
    monkeypatch.setattr(cli, "_preflight_local_models", _noop)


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
    monkeypatch.setattr(cli, "_preflight_local_models", _noop)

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
    monkeypatch.setattr(cli, "_preflight_local_models", _noop)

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


# --- the model identity preflight (issue #87) -------------------------------------------------


PROBE_SCRIPTED: list[dict[str, Any]] = []
PROBE_REQUESTS: list[dict[str, Any]] = []


class _ProbeHandler(BaseHTTPRequestHandler):
    """Serves one scripted chat-completion body per request and records what arrived."""

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length))
        PROBE_REQUESTS.append(body)
        payload = PROBE_SCRIPTED.pop(0) if PROBE_SCRIPTED else {"choices": [{"message": {"content": "OK"}}]}
        encoded = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, format: str, *args: object) -> None:
        """Keep the fake server quiet."""


@pytest.fixture
def fake_model_server() -> Iterator[str]:
    """A loopback model server whose chat-completion answers the test scripts; stops when the test ends.
    The same pattern as tests/test_models.py's `fake_server`: no test ever probes the real port."""
    PROBE_SCRIPTED.clear()
    PROBE_REQUESTS.clear()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _ProbeHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def _never_cluster(*_args: object, **_kwargs: object) -> None:
    pytest.fail("a cluster command ran even though the identity preflight should have stopped the match")


def _patch_no_cluster(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every cluster touchpoint fails the test if it runs: the preflight tests prove the probe
    stops the match before any of them."""
    monkeypatch.setattr(cli.cluster, "cluster_up", _never_cluster)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _never_cluster)
    monkeypatch.setattr(cli.cluster, "wait_ready", _never_cluster)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _never_cluster)
    monkeypatch.setattr(cli.cluster, "cluster_down", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _never_cluster)
    monkeypatch.setattr(cli, "capture", _never_cluster)


def test_a_local_model_answering_the_wrong_name_stops_the_match_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, fake_model_server: str
) -> None:
    """Issue #87: a server that answers as a different model than asked is stopped by the
    preflight probe in seconds — a `SystemExit` naming the model and the server — before the
    cluster factory is ever called, and the probe is not retried."""
    monkeypatch.setattr(cli, "LOCAL_MODEL_URL", fake_model_server)
    _patch_no_cluster(monkeypatch)
    PROBE_SCRIPTED.append({"choices": [{"message": {"content": "OK"}}], "model": "qwen4-35b-20260101"})
    with pytest.raises(SystemExit) as raised:
        cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"])
    message = str(raised.value)
    assert "qwen4-35b-20260101" in message, "the error names the model that answered"
    assert "qwen4-35b" in message, "the error names the requested model"
    assert fake_model_server in message, "the error names the server"
    assert len(PROBE_REQUESTS) == 1, "the identity error is not retried: exactly one probe was made"


def test_the_preflight_probe_lets_a_correct_local_model_play(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_model_server: str
) -> None:
    """With a correct fake server the probe passes and the match proceeds: the probe is one
    small call through the match's own adapter, and it is not recorded."""
    (tmp_path / "standin-wrong-port.json").write_text("{}")
    monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
    monkeypatch.setattr(cli.match, "load_break", _noop)
    monkeypatch.setattr(cli.cluster, "cluster_up", _noop)
    monkeypatch.setattr(cli.cluster, "install_stand_in", _noop)
    monkeypatch.setattr(cli.cluster, "wait_ready", _noop)
    monkeypatch.setattr(cli.cluster, "create_agent_rbac", _noop)
    monkeypatch.setattr(cli.cluster, "cluster_down", _noop)
    monkeypatch.setattr(cli.kubeclient, "build_clients", _no_clients)
    monkeypatch.setattr(cli, "capture", _no_manifests)
    monkeypatch.setattr(cli, "LOCAL_MODEL_URL", fake_model_server)

    async def stand_in_match(*args: object, **kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(recording_path="recording.jsonl", verdict=None, validation=None, stopped_by_budget=False)

    monkeypatch.setattr(cli.match, "play_match", stand_in_match)
    PROBE_SCRIPTED.append({"choices": [{"message": {"content": "OK"}}], "model": "qwen4-35b"})
    assert cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"]) == 0
    assert len(PROBE_REQUESTS) == 1, "one probe call"
    assert PROBE_REQUESTS[0]["model"] == "qwen4-35b"
    assert PROBE_REQUESTS[0]["messages"] == [{"role": "user", "content": cli.PREFLIGHT_PROMPT}]


def test_a_run_whose_local_model_answers_the_wrong_name_stops_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, fake_model_server: str
) -> None:
    """The run command probes before its first cluster rises, exactly as the match command does."""
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    _patch_no_cluster(monkeypatch)
    monkeypatch.setattr(cli, "LOCAL_MODEL_URL", fake_model_server)
    PROBE_SCRIPTED.append({"choices": [{"message": {"content": "OK"}}], "model": "some-other-model"})
    plan_path = _write_run_plan(tmp_path, breaks=["free"])
    with pytest.raises(SystemExit, match="some-other-model"):
        cli.main(["run", "--plan", str(plan_path)])
    assert len(PROBE_REQUESTS) == 1, "exactly one probe was made"


def test_a_preflight_probe_to_a_failing_server_is_not_retried(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe is a seconds-long check (issue #87): a server that answers 500 costs ONE
    attempt, not the adapter's retry budget — otherwise a hung server would cost minutes
    per model before the match stops."""
    attempts: list[int] = []

    class _FailingHandler(BaseHTTPRequestHandler):
        """Answers every request with a bare 500 and counts them."""

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            self.rfile.read(length)
            attempts.append(1)
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            """Keep the fake server quiet."""

    server = ThreadingHTTPServer(("127.0.0.1", 0), _FailingHandler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.setattr(cli, "LOCAL_MODEL_URL", f"http://127.0.0.1:{server.server_address[1]}")
        _patch_no_cluster(monkeypatch)
        with pytest.raises(SystemExit, match="preflight call"):
            cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"])
        assert len(attempts) == 1, "the probe is not retried: a failing server costs one attempt"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_a_match_that_answers_the_wrong_model_exits_with_a_clean_error(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """Issue #87: an identity error mid-match is a clean error and exit 1 — never a traceback,
    and no verdict, so it can never count as a loss or a refusal."""
    _patch_match_lifecycle(monkeypatch, tmp_path)

    async def wrong_model_match(plan: match.MatchPlan, **kwargs: object) -> SimpleNamespace:
        raise ModelIdentityError(
            "the local model server at http://127.0.0.1:1 answered as 'qwen4-35b-20260101', "
            "but the match asked for 'qwen4-35b': the wrong model is answering"
        )

    monkeypatch.setattr(cli.match, "play_match", wrong_model_match)
    code = cli.main(["match", "--break", "standin-wrong-port", "--on-call", "qwen4-35b", "--keep"])
    assert code == 1
    out = capsys.readouterr()
    assert "error: the local model server" in out.err
    assert "verdict" not in out.out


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
    monkeypatch.setattr(cli, "_preflight_local_models", _noop)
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


# --- the run command (issue #42) -------------------------------------------------------------


def _write_run_plan(
    tmp_path: Path,
    *,
    breaks: list[str],
    breaker_models: list[str] | None = None,
    oncall_models: list[str] | None = None,
    recordings_dir: Path | None = None,
    cap_usd: int = 12,
    seen: list[Path] | None = None,
) -> Path:
    """One run plan file under tmp_path, every key `parse_run_plan` requires."""
    recs = recordings_dir or tmp_path / "recordings"
    recs.mkdir(parents=True, exist_ok=True)
    lines = [
        "breaks:",
        *(f"  - {entry}" for entry in breaks),
        "breaker_models:",
        *(f"  - {name}" for name in breaker_models or [cli.LOCAL_MODEL]),
        "oncall_models:",
        *(f"  - {name}" for name in oncall_models or [cli.LOCAL_MODEL]),
        f"cap_usd: {cap_usd}",
        "shop: standin",
        "cluster: pager-duel",
        f'recordings_dir: "{recs}"',
        *(["seen: []"] if not seen else ["seen:", *(f'  - "{p}"' for p in seen)]),
    ]
    plan_path = tmp_path / "pilot-plan.yaml"
    plan_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return plan_path


def _patch_run_lifecycle(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The match lifecycle plus the run's own seams: the run ledger lands under tmp_path and the
    teardown is a no-op, so a test drives cmd_run without a cluster."""
    _patch_match_lifecycle(monkeypatch, tmp_path)
    monkeypatch.setattr(cli, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(cli.cluster, "cluster_down", _noop)


def _accepted_invention(
    recording: Path, *, stopped_by_budget: bool = False, break_label: str = "free-0"
) -> match.Invention:
    """One invented break that validated: what a resumed run replays instead of inventing again.
    `break_label` is the entry's own label — the real `invent_break` emits the event with it."""
    return match.Invention(
        diff=[
            {
                "op": "update",
                "kind": "Service",
                "name": "frontend",
                "fields": {"spec.ports.0.targetPort": [8000, 53117]},
            }
        ],
        alert="the frontend is not serving",
        validation=Validation(passed=True, rules={"checks_fail": True, "no_self_heal": True}, repeats=False),
        event={"type": "break", "break": break_label, "repeats": False},
        repeats=False,
        recording=recording,
        stopped_by_budget=stopped_by_budget,
    )


def _match_result(recording: Path, *, stopped_by_budget: bool = False) -> match.MatchResult:
    return match.MatchResult(
        validation=None, verdict=None, recording_path=recording, stopped_by_budget=stopped_by_budget
    )


def test_run_parses_its_arguments() -> None:
    args = cli.build_parser().parse_args(["run", "--plan", "pilot-plan.yaml"])
    assert args.plan == Path("pilot-plan.yaml")
    assert args.run_id is None, "the run id defaults to the plan file's stem"
    assert args.hosted is False
    assert args.model_url is None
    assert args.kubeconfig == ".cluster/kubeconfig"


def test_the_grid_invents_one_break_and_replays_it_for_every_oncall_model(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Issue #42's done-when: one free entry against two on-call models — the breaker invents
    once, and every on-call model faces the same change and the same alert."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    invented: list[tuple[match.MatchPlan, dict[str, object]]] = []
    replays: list[tuple[match.MatchPlan, dict[str, object]]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append((plan, kwargs))
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append((plan, kwargs))
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    code = cli.main(["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"])
    assert code == 0
    assert len(invented) == 1, "the breaker runs once for the entry, not once per on-call model"
    assert invented[0][0].oncall_model == cli.LOCAL_MODEL, "the invention's match event names the first on-call"
    assert invented[0][0].break_name is None, "the invention's match carries no break script"
    assert [plan.oncall_model for plan, _ in replays] == [cli.LOCAL_MODEL, "gpt-oss-120b"], "plan order"
    assert replays[0][1]["invention"] is replays[1][1]["invention"], "both replays face the one accepted break"
    invention_name = Path(cast("Path", invented[0][1]["recording"])).name
    assert invention_name.endswith("-free-0.jsonl"), "the invention's recording is <stamp>-<label>.jsonl"
    replay_names = [Path(cast("Path", kwargs["recording"])).name for _, kwargs in replays]
    assert replay_names == [
        f"{invention_name[: -len('.jsonl')]}-{oncall}.jsonl" for oncall in (cli.LOCAL_MODEL, "gpt-oss-120b")
    ], "each replay's recording is <stamp>-<label>-<oncall>.jsonl — never one shared file"

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        for oncall in (cli.LOCAL_MODEL, "gpt-oss-120b"):
            key = match_key("free-0", cli.LOCAL_MODEL, oncall)
            assert ledger.status(key) == "done"
            assert ledger.recording_of(key) is not None
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "done"
        assert ledger.accepted_break(break_key("free-0", cli.LOCAL_MODEL)) is not None
    finally:
        ledger.close()


def test_a_second_run_skips_the_done_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])
    counts = {"invent": 0, "replay": 0}

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        counts["invent"] += 1
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        counts["replay"] += 1
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    args = ["run", "--plan", str(plan_path)]
    assert cli.main(args) == 0
    capsys.readouterr()
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert counts == {"invent": 1, "replay": 1}, "the second run invents and replays nothing"
    assert "skip free-0|qwen4-35b|qwen4-35b (done)" in out


def test_an_interrupted_replay_replays_with_the_same_break(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Issue #42's second done-when: an interrupted on-call match resumes with the same break."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    replays: list[dict[str, object]] = []
    made: list[match.Invention] = []
    calls = 0

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invention = _accepted_invention(cast("Path", kwargs["recording"]))
        made.append(invention)
        return invention

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        nonlocal calls
        calls += 1
        replays.append(kwargs)
        if calls == 1:
            raise ValueError("the forward died mid-round")
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    args = ["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]
    assert cli.main(args) == 1, "a raised match stops the run"
    assert cli.main(args) == 0
    assert len(made) == 1, "the resumed run reuses the accepted break; it never invents again"
    assert len(replays) == 3, "the interrupted replay plays again, and the second on-call plays once"
    resumed = cast("match.Invention", replays[1]["invention"])
    assert resumed.diff == made[0].diff
    assert resumed.alert == made[0].alert
    assert resumed.event == made[0].event
    assert resumed.validation.passed is True

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        for oncall in (cli.LOCAL_MODEL, "gpt-oss-120b"):
            key = match_key("free-0", cli.LOCAL_MODEL, oncall)
            assert ledger.status(key) == "done", "the final mark overwrites the interruption"
    finally:
        ledger.close()


@pytest.mark.parametrize(
    "error",
    [ModelCallError("every hosted key failed"), ModelIdentityError("the wrong model is answering")],
    ids=["call-error", "identity-error"],
)
def test_a_match_that_raises_is_marked_interrupted_and_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str], error: Exception
) -> None:
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        raise error

    replays: list[dict[str, object]] = []

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert replays == [], "the entry's on-call matches are not played after a stopped run"
    err = capsys.readouterr().err
    assert f"error: {error}" in err

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "interrupted"
    finally:
        ledger.close()


def test_an_identity_error_in_a_replayed_match_marks_it_interrupted_and_stops_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The identity error's clean stop covers the replay path too: the match is marked
    interrupted, the run stops with exit 1, and no key material or traceback escapes."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        raise ModelIdentityError(
            "the local model server at http://127.0.0.1:1 answered as 'qwen4-35b', "
            "but the match asked for 'gpt-oss-120b': the wrong model is answering"
        )

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert "error: the local model server" in capsys.readouterr().err

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(match_key("free-0", cli.LOCAL_MODEL, cli.LOCAL_MODEL)) == "interrupted"
    finally:
        ledger.close()


def test_a_budget_stop_pauses_the_run_without_playing_further_matches(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    replays: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        return _match_result(cast("Path", kwargs["recording"]), stopped_by_budget=True)

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]) == 0
    assert len(replays) == 1, "a paused run plays no further match"
    assert "the run pauses" in capsys.readouterr().out

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        first = match_key("free-0", cli.LOCAL_MODEL, cli.LOCAL_MODEL)
        second = match_key("free-0", cli.LOCAL_MODEL, "gpt-oss-120b")
        assert ledger.status(first) == "interrupted", "the stopped match is marked interrupted"
        assert ledger.status(second) == "pending", "the match after a pause was never touched"
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "done", "the invention finished before the pause"
    finally:
        ledger.close()


def test_an_invention_stopped_by_budget_pauses_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The invention's own budget stop: marked interrupted — never done, nothing validated — and
    the entry's replays are not played; a resumed run invents again (issue #42)."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    replays: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]), stopped_by_budget=True)

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]) == 0
    assert replays == [], "a paused invention plays no replay"
    assert "the run pauses" in capsys.readouterr().out

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "interrupted", "a stopped invention is never done"
        assert ledger.status(match_key("free-0", cli.LOCAL_MODEL, cli.LOCAL_MODEL)) == "pending"
    finally:
        ledger.close()


def test_a_run_whose_cap_cannot_hold_the_reservation_exits_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The whole-run reservation gate: a cap that cannot hold the hosted sides is refused before any cluster."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    monkeypatch.setattr(cli, "_budget_ledger", _tmp_budget_ledger(tmp_path))
    plan_path = _write_run_plan(
        tmp_path, breaks=["free"], oncall_models=["claude-sonnet-5-5", "claude-opus-5-5"], cap_usd=2
    )
    with pytest.raises(SystemExit, match="reservation"):
        cli.main(["run", "--plan", str(plan_path), "--hosted"])
    assert calls == [], "a run that cannot hold its reservation never builds a cluster"


def test_a_match_whose_reservation_no_longer_fits_pauses_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The per-match gate: the run pauses instead of passing the cap once the next match's reservation no longer fits."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(
        tmp_path, breaks=["free"], oncall_models=["claude-sonnet-5-5", "claude-opus-5-5"], cap_usd=3
    )
    ledger = BudgetLedger(tmp_path / "budget.db", 3.0)

    def fake_budget(_cap: float) -> BudgetLedger:
        return ledger

    monkeypatch.setattr(cli, "_budget_ledger", fake_budget)
    monkeypatch.setattr(cli, "read_keys", _synthetic_keys)
    replays: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        if len(replays) == 1:
            ledger.commit(2.00, model="claude-sonnet-5-5")
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path), "--hosted"]) == 0
    assert len(replays) == 1, "the second match never plays once the cap cannot hold it"
    assert len(calls) == 2, "the invention and the first match bring up clusters; the paused one never does"
    assert "the run pauses" in capsys.readouterr().out

    run_ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        first = match_key("free-0", cli.LOCAL_MODEL, "claude-sonnet-5-5")
        second = match_key("free-0", cli.LOCAL_MODEL, "claude-opus-5-5")
        assert run_ledger.status(first) == "done", "the match that fit played and finished"
        assert run_ledger.status(second) == "pending", "the paused match was never touched"
    finally:
        run_ledger.close()
    ledger.close()


def test_a_hosted_model_in_the_plan_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=["claude-sonnet-5-5"])
    with pytest.raises(SystemExit, match="--hosted"):
        cli.main(["run", "--plan", str(plan_path)])
    assert calls == []


def test_an_unknown_model_in_the_plan_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free"], breaker_models=["claude-nobody-heard-of-it"])
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "claude-nobody-heard-of-it" in err
    for name in KNOWN_MODELS:
        assert name in err
    assert calls == []


def test_a_missing_break_script_is_refused_by_name_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    monkeypatch.setattr(cli, "BREAKS_DIR", tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["no-such-script"])
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "no-such-script" in err, "the error names the missing script"
    assert "does not exist" in err
    assert calls == []


@pytest.mark.parametrize(
    "plan_kwargs",
    [
        {"breaks": ["free|bad"]},
        {"breaks": ["free"], "breaker_models": ["qwen4-35b|bad"]},
        {"breaks": ["free"], "oncall_models": ["bad|model"]},
    ],
    ids=["break-entry", "model-name", "oncall-name"],
)
def test_a_pipe_in_a_break_entry_or_model_name_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, plan_kwargs: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, **plan_kwargs)
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert "pipe-separated" in capsys.readouterr().err, "the error names the ledger-key reason"
    assert calls == [], "a plan that cannot build ledger keys never builds a cluster"


def test_the_fingerprints_seed_from_the_runs_recordings_directory_and_seen_files(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _patch_run_lifecycle(monkeypatch, tmp_path)
    recs = tmp_path / "recordings"
    validation = {
        "passed": True,
        "rules": {
            "checks_fail": True,
            "no_self_heal": True,
            "replay_same_failure": True,
            "repair_heals": True,
            "inside_shop": True,
        },
    }

    def match_recording(path: Path, service: str) -> None:
        append_event(path, {"type": "match", "break": "free", "requested_breaker_model": cli.LOCAL_MODEL})
        append_event(
            path,
            {
                "type": "break",
                "break": "free",
                "repeats": False,
                "validation": validation,
                "diff": [
                    {
                        "op": "update",
                        "kind": "Service",
                        "name": service,
                        "fields": {"spec.ports.0.targetPort": [8000, 53117]},
                    }
                ],
            },
        )

    match_recording(recs / "old-match.jsonl", "frontend")
    history = tmp_path / "history"
    history.mkdir()
    earlier = history / "earlier-match.jsonl"
    match_recording(earlier, "backend")
    plan_path = _write_run_plan(tmp_path, breaks=["free"], recordings_dir=recs, seen=[earlier])
    invented: list[match.MatchPlan] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append(plan)
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path)]) == 0
    assert len(invented) == 1
    assert invented[0].fingerprints_seen == {"misrouted-port:frontend", "misrouted-port:backend"}, (
        "the seed is the run's recordings directory plus the plan's seen files"
    )


def test_resume_reuses_the_accepted_break_and_skips_the_done_replay(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """First run: the invention and the first replay finish, the second raises. Second run: the
    first replay is skipped as done and the second plays with the rebuilt Invention."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    replays: list[dict[str, object]] = []
    made: list[match.Invention] = []
    calls = 0

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invention = _accepted_invention(cast("Path", kwargs["recording"]))
        made.append(invention)
        return invention

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        nonlocal calls
        calls += 1
        replays.append(kwargs)
        if calls == 2:
            raise ValueError("the forward died mid-round")
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    args = ["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]
    assert cli.main(args) == 1
    capsys.readouterr()
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert len(made) == 1, "the accepted break is invented once across both invocations"
    assert len(replays) == 3, "the done replay is skipped; only the interrupted one plays again"
    assert f"skip {match_key('free-0', cli.LOCAL_MODEL, cli.LOCAL_MODEL)} (done)" in out
    resumed = cast("match.Invention", replays[2]["invention"])
    assert resumed.diff == made[0].diff
    assert resumed.alert == made[0].alert
    assert resumed.event == made[0].event
    assert resumed.validation.passed is True


def test_a_done_invention_with_no_payload_invents_again(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """A done key with no payload is a gap the run never trusts: it invents again (issue #42)."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])
    seeded = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    seeded.mark_done(break_key("free-0", cli.LOCAL_MODEL), "a-recording-that-is-gone.jsonl")
    seeded.store_plan_hash(hashlib.sha256(plan_path.read_bytes()).hexdigest())
    seeded.close()

    invented: list[dict[str, object]] = []
    replays: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append(kwargs)
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path)]) == 0
    assert len(invented) == 1, "the gap is filled, not trusted"
    assert len(replays) == 1

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        document = ledger.accepted_break(break_key("free-0", cli.LOCAL_MODEL))
        assert document is not None, "the resumed invention saves its payload"
        assert document["break"]["diff"]
    finally:
        ledger.close()


def test_a_rejected_invention_plays_no_replays(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A break that did not validate is sent to nobody (issue #42): the verdict is recorded,
    the entry's on-call matches are not played, and the run carries on."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])
    invented: list[dict[str, object]] = []
    replays: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append(kwargs)
        return match.Invention(
            diff=[],
            alert=None,
            validation=Validation(passed=False, rules={"checks_fail": False}, repeats=False),
            event={"type": "break", "break": "free-0", "repeats": False},
            repeats=False,
            recording=cast("Path", kwargs["recording"]),
        )

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        replays.append(kwargs)
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    args = ["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]
    assert cli.main(args) == 0
    assert len(invented) == 1
    assert replays == [], "a rejected break is sent to nobody"
    assert "did not validate" in capsys.readouterr().out

    assert cli.main(args) == 0, "the second run resumes cleanly"
    assert len(invented) == 1, "the rejected verdict is reused on resume, not invented again"
    assert replays == [], "the resumed run plays no replay for a rejected break either"

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "done", "the verdict is recorded"
        assert ledger.status(match_key("free-0", cli.LOCAL_MODEL, cli.LOCAL_MODEL)) == "pending"
    finally:
        ledger.close()


def test_a_shop_that_never_warmed_up_leaves_the_entry_to_a_later_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The warm-up failure: no break was measured, so the entry is marked interrupted (a
    resumed run retries the invention) and the run carries on to the next entry."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free", "standin-wrong-port"], oncall_models=[cli.LOCAL_MODEL])
    invented: list[str] = []
    scripted: list[dict[str, object]] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append(cast("str", kwargs["break_label"]))
        return match.Invention(
            diff=[],
            alert=None,
            validation=Validation(passed=False, rules={}, repeats=False),
            event=None,
            repeats=False,
            recording=cast("Path", kwargs["recording"]),
        )

    async def fake_play(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        scripted.append(kwargs)
        return _match_result(tmp_path / "recordings" / "scripted.jsonl")

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_match", fake_play)

    assert cli.main(["run", "--plan", str(plan_path)]) == 0
    assert invented == ["free-0"], "only the free entry invents"
    assert len(scripted) == 1, "the next entry plays despite the warm-up failure"
    assert "never warmed up" in capsys.readouterr().out

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "interrupted", "a warm-up failure is never done"
        assert ledger.status(match_key("standin-wrong-port", "scripted", cli.LOCAL_MODEL)) == "done"
    finally:
        ledger.close()


def test_a_scripted_entry_plays_once_per_oncall_model(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _patch_run_lifecycle(monkeypatch, tmp_path)

    def load_script(name: str, directory: Path) -> list[Any]:
        return []

    monkeypatch.setattr(cli.match, "load_break", load_script)
    plan_path = _write_run_plan(
        tmp_path, breaks=["standin-wrong-port"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"]
    )
    scripted: list[tuple[match.MatchPlan, dict[str, object]]] = []

    async def fake_play(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        scripted.append((plan, kwargs))
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "play_match", fake_play)

    code = cli.main(["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"])
    assert code == 0
    assert [plan.oncall_model for plan, _ in scripted] == [cli.LOCAL_MODEL, "gpt-oss-120b"]
    assert all(plan.break_name == "standin-wrong-port" for plan, _ in scripted)
    assert all(plan.breaker_model == "scripted" for plan, _ in scripted)
    assert all(kwargs["recorder_dir"] == tmp_path / "recordings" for _, kwargs in scripted), (
        "the scripted recordings land in the plan's recordings directory"
    )
    recordings = [Path(cast("Path", kwargs["recording"])) for _, kwargs in scripted]
    assert all(
        rec.name.endswith(f"-standin-wrong-port-{oncall}.jsonl")
        for rec, oncall in zip(recordings, (cli.LOCAL_MODEL, "gpt-oss-120b"), strict=True)
    ), "each scripted match's recording is <stamp>-<label>-<oncall>.jsonl, the name the run composed and checked"
    assert len(set(recordings)) == 2, "the two on-call matches never share one recording file"

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        for oncall, rec in zip((cli.LOCAL_MODEL, "gpt-oss-120b"), recordings, strict=True):
            key = match_key("standin-wrong-port", "scripted", oncall)
            assert ledger.status(key) == "done"
            assert ledger.recording_of(key) == str(rec)
    finally:
        ledger.close()


def test_a_lifecycle_failure_is_a_clean_error_and_marks_the_match_interrupted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A cluster-lifecycle failure — kind down, install broken — stops the run cleanly: the
    invention is marked interrupted, the error is one line, and the run exits 1."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])

    def fail_up(name: str, kubeconfig: Path) -> None:
        raise RuntimeError("kind could not start the node")

    monkeypatch.setattr(cli.cluster, "cluster_up", fail_up)
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert "error: kind could not start the node" in capsys.readouterr().err
    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "interrupted"
    finally:
        ledger.close()


def test_a_duplicate_break_entry_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two identical entries would share one ledger key: the second match would be silently
    skipped as done. The plan is refused whole, before any cluster exists."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))

    async def fake_play(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(Path("composed.jsonl"))

    monkeypatch.setattr(cli.match, "play_match", fake_play)
    plan_path = _write_run_plan(tmp_path, breaks=["standin-wrong-port", "standin-wrong-port"])
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert "duplicate" in capsys.readouterr().err
    assert calls == []


def test_a_repeated_free_entry_plays_again_under_its_own_label(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The pilot plan declares its 20 breaks by repeating `free`: a free entry's label is
    composed from its position, so a repeat never shares a ledger key, and the breaker cycles
    across the plan's breaker models."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    plan_path = _write_run_plan(
        tmp_path, breaks=["free", "free"], breaker_models=[cli.LOCAL_MODEL, cli.SECOND_LOCAL_MODEL]
    )
    invented: list[match.MatchPlan] = []

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        invented.append(plan)
        return _accepted_invention(cast("Path", kwargs["recording"]), break_label=cast("str", kwargs["break_label"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    args = ["run", "--plan", str(plan_path), "--model-url", "http://127.0.0.1:9999"]
    assert cli.main(args) == 0, "a repeated free entry is not a duplicate entry"
    assert [plan.breaker_model for plan in invented] == [cli.LOCAL_MODEL, cli.SECOND_LOCAL_MODEL], (
        "the breakers cycle by entry position"
    )

    ledger = RunLedger(tmp_path / ".runs" / plan_path.stem / "state.db")
    try:
        assert ledger.status(break_key("free-0", cli.LOCAL_MODEL)) == "done"
        assert ledger.status(break_key("free-1", cli.SECOND_LOCAL_MODEL)) == "done"
    finally:
        ledger.close()


def test_a_repeated_scripted_break_is_refused_even_beside_a_repeated_free(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Letting `free` repeat must not weaken the guard: two entries of one script still share
    one ledger key, and the whole plan is refused before any cluster exists."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free", "free", "standin-wrong-port", "standin-wrong-port"])
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    assert "duplicate" in capsys.readouterr().err
    assert calls == []


def test_a_script_named_like_a_free_entry_is_refused_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A break script named `free-0` composes the same recording names as free entry 0: the two
    matches would append into one file. The plan is refused whole, before any cluster exists."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    (tmp_path / "free-0.json").write_text("{}", encoding="utf-8")

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    async def fake_play(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)
    monkeypatch.setattr(cli.match, "play_match", fake_play)
    plan_path = _write_run_plan(tmp_path, breaks=["free", "free-0"])
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "free-0" in err
    assert "one recording file" in err
    assert calls == [], "a plan whose names collide never builds a cluster"


def test_a_cap_usd_of_zero_is_refused_naming_the_plan_key(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The run has no --cap flag: the cap is the plan file's cap_usd, and the gate names it."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=["claude-sonnet-5-5"], cap_usd=0)
    with pytest.raises(SystemExit, match="cap_usd"):
        cli.main(["run", "--plan", str(plan_path), "--hosted"])
    assert calls == []


def test_the_run_id_error_names_the_id_the_run_resolved(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default run id is the plan file's stem: when it is not a single segment, the error
    must name that id, never print 'None' for an id the operator never typed."""
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    recs = tmp_path / "recordings"
    recs.mkdir()
    plan_path = tmp_path / "weird\\plan.yaml"
    plan_path.write_text(
        "breaks:\n  - free\nbreaker_models:\n  - qwen4-35b\noncall_models:\n  - qwen4-35b\n"
        "cap_usd: 12\nshop: standin\ncluster: pager-duel\n"
        f'recordings_dir: "{recs}"\nseen: []\n',
        encoding="utf-8",
    )
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "must be a single path segment" in err
    assert "None" not in err
    assert calls == []


class _FixedDatetime:
    """A `datetime` whose `now` is one fixed instant, so a run's composed recording names are known."""

    @staticmethod
    def now(tz: timezone) -> datetime:
        return datetime(2026, 12, 17, 12, 0, 0, tzinfo=tz)


def test_an_existing_recording_name_stops_the_run_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A composed recording name already on disk would merge two matches: the run refuses before any cluster."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    monkeypatch.setattr(cli, "datetime", _FixedDatetime)
    plan_path = _write_run_plan(tmp_path, breaks=["free"])
    (tmp_path / "recordings" / "20261217T120000Z-free-0.jsonl").write_text("", encoding="utf-8")
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "already exists" in err
    assert "20261217T120000Z-free-0.jsonl" in err
    assert calls == [], "a run that would merge two recordings never builds a cluster"


def test_an_existing_scripted_recording_name_stops_the_run_before_the_cluster(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A scripted entry's composed name is checked before the cluster too: since issue #72 it is
    the very name the match writes, so a file on disk under it would merge two matches."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    monkeypatch.setattr(cli, "datetime", _FixedDatetime)
    plan_path = _write_run_plan(tmp_path, breaks=["standin-wrong-port"])
    name = f"20261217T120000Z-standin-wrong-port-{cli.LOCAL_MODEL}.jsonl"
    (tmp_path / "recordings" / name).write_text("", encoding="utf-8")
    assert cli.main(["run", "--plan", str(plan_path)]) == 1
    err = capsys.readouterr().err
    assert "already exists" in err
    assert name in err
    assert calls == [], "a scripted entry whose recording exists never builds a cluster"


def test_a_plan_edited_mid_run_is_refused_naming_the_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Issue #71: free-break labels are positional, so an edited plan remaps the ledger's keys
    under a resume. The run stores the plan's hash with its first match and refuses a changed
    plan, naming the run id — a new plan is a new run."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free"], oncall_models=[cli.LOCAL_MODEL, "gpt-oss-120b"])

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    first = ["run", "--plan", str(plan_path), "--run-id", "overnight-1", "--model-url", "http://127.0.0.1:9999"]
    assert cli.main(first) == 0, "the first run stores the plan's hash"
    after_first = len(calls)

    # The operator edits the plan between the pause and the resume: the breaker list changes,
    # so every free-<j> label names a different model under the same ledger keys.
    text = plan_path.read_text(encoding="utf-8")
    edited = text.replace(
        f"breaker_models:\n  - {cli.LOCAL_MODEL}",
        f"breaker_models:\n  - {cli.SECOND_LOCAL_MODEL}",
    )
    assert edited != text, "the edit must change the plan file"
    plan_path.write_text(edited, encoding="utf-8")

    assert cli.main(first) == 1
    err = capsys.readouterr().err
    assert "has changed" in err
    assert "overnight-1" in err, "the error names the run whose plan changed"
    assert len(calls) == after_first, "a refused resume plays no match and builds no cluster"


def test_a_run_from_before_the_guard_refuses_a_resume(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A ledger paused under the pre-fix version holds match rows but no plan hash: the plan it
    started with is unknowable, so a resume is refused instead of adopting the current file
    blindly (issue #71)."""
    _patch_run_lifecycle(monkeypatch, tmp_path)
    calls: list[tuple[str, ...]] = []
    monkeypatch.setattr(cli.cluster, "cluster_up", _recorder(calls))
    plan_path = _write_run_plan(tmp_path, breaks=["free"])
    legacy = RunLedger(tmp_path / ".runs" / "overnight-0" / "state.db")
    legacy.mark_interrupted(match_key("free-0", cli.LOCAL_MODEL, cli.LOCAL_MODEL))
    legacy.close()

    async def fake_invent(plan: match.MatchPlan, **kwargs: object) -> match.Invention:
        return _accepted_invention(cast("Path", kwargs["recording"]))

    async def fake_replay(plan: match.MatchPlan, **kwargs: object) -> match.MatchResult:
        return _match_result(cast("Path", kwargs["recording"]))

    monkeypatch.setattr(cli.match, "invent_break", fake_invent)
    monkeypatch.setattr(cli.match, "play_replayed_match", fake_replay)

    assert cli.main(["run", "--plan", str(plan_path), "--run-id", "overnight-0"]) == 1
    err = capsys.readouterr().err
    assert "overnight-0" in err, "the error names the run whose plan cannot be verified"
    assert "cannot be verified" in err
    assert calls == [], "a refused resume never builds a cluster"


# --- the results command ------------------------------------------------------------------------


def test_results_parses_its_arguments() -> None:
    args = cli.build_parser().parse_args(["results"])
    assert args.recordings == Path("recordings")
    args = cli.build_parser().parse_args(["results", "--recordings", "elsewhere"])
    assert args.recordings == Path("elsewhere")


def test_results_prints_a_table_per_group(capsys: pytest.CaptureFixture[str]) -> None:
    """`pager-duel results` exits 0 over the committed recordings: one `group:` header per
    group in alphabetical order, one grid row per (breaker, on-call) pair within that group,
    and refusals shown, never hidden."""
    assert cli.main(["results"]) == 0
    out = capsys.readouterr().out
    assert "refused" in out
    summaries = results.summarize_recordings(Path("recordings"))
    groups = sorted({s.group for s in summaries})
    headers = [line for line in out.splitlines() if line.startswith("group: ")]
    assert headers == [f"group: {group}" for group in groups]
    blocks = re.split(r"^group: ", out, flags=re.MULTILINE)[1:]
    assert len(blocks) == len(groups)
    for block, group in zip(blocks, groups, strict=True):
        grid_part = block.split("\ngrid\n", 1)[1]
        rows = [line for line in grid_part.splitlines() if line.strip() and not line.startswith("breaker")]
        pairs = {(s.breaker_model, s.oncall_model) for s in summaries if s.group == group}
        assert len(rows) == len(pairs)


def test_results_over_an_empty_directory_says_so_without_failing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["results", "--recordings", str(tmp_path)]) == 0
    assert "no recordings" in capsys.readouterr().out


# --- the site command -----------------------------------------------------------------------------


def test_site_export_parses_its_arguments() -> None:
    args = cli.build_parser().parse_args(["site", "export"])
    assert args.site_command == "export"
    assert args.recordings == Path("recordings")
    assert args.out == Path("site/public/data")
    args = cli.build_parser().parse_args(["site", "export", "--recordings", "elsewhere", "--out", "other"])
    assert args.recordings == Path("elsewhere")
    assert args.out == Path("other")


def test_site_without_a_subcommand_exits_non_zero() -> None:
    with pytest.raises(SystemExit) as excinfo:
        cli.main(["site"])
    assert excinfo.value.code != 0


def test_site_export_writes_index_json_under_out(tmp_path: Path) -> None:
    out = tmp_path / "data"
    assert cli.main(["site", "export", "--recordings", "recordings", "--out", str(out)]) == 0
    assert (out / "index.json").is_file()
