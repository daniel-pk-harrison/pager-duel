"""The command line: the kind cluster lifecycle, the one-command match, the replay and the breaker probe.

Milestone 1 accepts one model, the local `qwen4-35b`; a hosted name is refused with a
pointer at milestone 3, before any cluster is touched. Every cluster command names its
kubeconfig (default `.cluster/kubeconfig`) and its cluster name, which must be this
project's own. The scripted match's breaker applies the break script deterministically;
the on-call side is a real model on the local server. Customer checks run through a
fresh port-forward per round, so the Service is resolved again every round and a break
that repoints it fails the round it landed in.

`match --shop real` plays on the installed demo shop: the monitoring reader is wired
in, so regression measurements include the monitoring stack's health, and the
off-limits inventory comes from the install. The stand-in match keeps the
replica-count stub and the empty inventory.
"""

import argparse
import asyncio
import contextlib
import dataclasses
import hashlib
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import yaml
from mcp.server import Server

from pager_duel import cluster, install, kubeclient, match, monitoring, snapshot
from pager_duel.agents import AgentResult, BreakerAgent, OncallAgent, Step
from pager_duel.checks import Check, RoundResult, load_checks, run_round
from pager_duel.models import LocalOpenAIAdapter, Usage
from pager_duel.recording import append_event, read_events
from pager_duel.referee import shares_a_failure
from pager_duel.resources import parse_resource_id
from pager_duel.snapshot import Change, apply_diff, capture
from pager_duel.tools import KubeClient, MonitoringReader, Side, make_server

LOCAL_MODEL = "qwen4-35b"
"""The one model milestone 1 plays with: the local server's standard Qwen4."""

LOCAL_MODEL_URL = "http://127.0.0.1:9932"

HOSTED_MODELS = frozenset({"claude-opus-5-5", "claude-sonnet-5-5"})
"""The hosted models milestone 3 unlocks, with the spending cap; refused here by name."""

DEFAULT_CLUSTER = "pager-duel"
DEFAULT_KUBECONFIG = ".cluster/kubeconfig"
NAMESPACE = "shop"
FRONTEND_SERVICE = "frontend"
FRONTEND_PORT = 8000
SCRIPTED_BREAKER = "scripted"
"""The breaker side of a milestone-1 match is the break script, not a model."""

REPO_ROOT = cluster.REPO_ROOT
SHOP_CHECKS = REPO_ROOT / "shop" / "standin" / "checks.json"
REAL_CHECKS = REPO_ROOT / "shop" / "real" / "checks.json"
INVENTORY_PATH = REPO_ROOT / "shop" / "real" / "inventory.yaml"
BREAKS_DIR = REPO_ROOT / "breaks"
RECORDINGS_DIR = REPO_ROOT / "recordings"

FRONTEND_PROXY_SERVICE = "frontend-proxy"
"""The real shop's storefront proxy: the customer checks and the match's checks run through it."""

FRONTEND_PROXY_PORT = 8080

FORWARD_BIND_TIMEOUT_S = 20.0
"""How long a round waits for its port-forward to bind before recording itself failed."""

REPLAY_SETTLE_S = 5.0
"""The pause between re-applying a recorded break and measuring its round."""


def require_local_model(name: str) -> str:
    """The milestone-1 model gate: only the local model plays; a hosted name is refused with its milestone."""
    if name in HOSTED_MODELS:
        raise SystemExit(
            f"{name} is a hosted model: hosted models arrive in milestone 3, with the spending cap. "
            f"Milestone 1 accepts only {LOCAL_MODEL}."
        )
    if name != LOCAL_MODEL:
        raise SystemExit(
            f"milestone 1 accepts only the local model {LOCAL_MODEL}; {name!r} is not known to it yet "
            "(the second local model arrives in milestone 3)."
        )
    return name


def require_cluster_name(name: str) -> str:
    """This project's own clusters only: `pager-duel` or `pager-duel-<something>`."""
    if name != DEFAULT_CLUSTER and not name.startswith(f"{DEFAULT_CLUSTER}-"):
        raise SystemExit(
            f"{name!r} is not this project's cluster: names must be {DEFAULT_CLUSTER!r} or start with {DEFAULT_CLUSTER!r}-"
        )
    return name


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def _wait_for_bind(port: int, timeout_s: float = FORWARD_BIND_TIMEOUT_S) -> bool:
    """Whether something is listening on the loopback port before the deadline passes."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=1.0):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def _stop_forward(forward: subprocess.Popen[bytes]) -> None:
    forward.terminate()
    try:
        forward.wait(timeout=10)
    except subprocess.TimeoutExpired:
        # A stuck port-forward must not outlive the round that opened it.
        forward.kill()
        forward.wait(timeout=10)


def service_forward_round(
    kubeconfig: Path, namespace: str, service: str, port: int
) -> Callable[[str, tuple[Check, ...]], RoundResult]:
    """One check round through a fresh port-forward of `service`; the local port comes from the round's base_url.

    Every round opens its own forward, so the Service is resolved again each time:
    a break that repoints the Service fails the round it landed in, instead of riding
    a tunnel opened before the break.
    """

    def run(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        local_port = urlsplit(base_url).port
        if local_port is None:
            raise ValueError(f"the forwarded round needs a port in its base_url: {base_url!r}")
        forward = subprocess.Popen(
            [
                "kubectl",
                "--kubeconfig",
                str(kubeconfig),
                "-n",
                namespace,
                "port-forward",
                f"svc/{service}",
                f"{local_port}:{port}",
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            # The bind alone proves nothing: a stranger on the port binds it too. This round's own forward must be alive.
            if not _wait_for_bind(local_port) or forward.poll() is not None:
                names = [check.name for check in checks]
                note = f"the port-forward to {service} never came up or died"
                return RoundResult(passed=[], failed=names, observed={name: note for name in names})
            return run_round(base_url, checks)
        finally:
            _stop_forward(forward)

    return run


class _ScriptAgent:
    """The breaker side of a scripted match: the break script applied deterministically, as one recorded step."""

    def __init__(self, client: snapshot.Client, namespace: str, changes: list[Change], prompt_sha256: str) -> None:
        self._client = client
        self._namespace = namespace
        self._changes = changes
        self._prompt_sha256 = prompt_sha256

    async def run(self) -> AgentResult:
        started = time.perf_counter()
        apply_diff(self._client, self._namespace, self._changes)
        step = Step(
            index=0,
            model=SCRIPTED_BREAKER,
            prompt_sha256=self._prompt_sha256,
            text=None,
            usage=Usage(input_tokens=0, output_tokens=0),
            latency_s=time.perf_counter() - started,
            tool_outcomes=[],
        )
        return AgentResult(steps=[step], stopped_by="done")


def _agent_factory(admin: kubeclient.KubernetesClient, changes: list[Change], prompt_sha256: str) -> match.AgentFactory:
    """The scripted match's agents: the breaker applies the script; the on-call is the real local model."""

    def make(side: Side, model: str, server: Server[Any], alert: str) -> _ScriptAgent | OncallAgent:
        if side == "breaker":
            return _ScriptAgent(admin, NAMESPACE, changes, prompt_sha256)
        return OncallAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, alert=alert)

    return make


def _free_agent_factory(plan: match.MatchPlan) -> match.AgentFactory:
    """The free-breaker match's agents: the breaker is the real local model inventing its own break;
    the on-call is the real local model, exactly as the scripted match's on-call is.
    """

    def make(side: Side, model: str, server: Server[Any], alert: str) -> BreakerAgent | OncallAgent:
        if side == "breaker":
            return BreakerAgent(
                LocalOpenAIAdapter(LOCAL_MODEL_URL, plan.breaker_model),
                server,
                fingerprints_seen=sorted(plan.fingerprints_seen),
                max_steps=plan.breaker_max_steps,
                wall_clock_s=plan.wall_clock_s,
            )
        return OncallAgent(LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, alert=alert)

    return make


def replica_regressions(admin: KubeClient) -> list[str]:
    """The replica-count regression surface: one name per Deployment that is not fully ready.

    Every unready workload names itself (issue #53), so one already-unhealthy
    deployment cannot hide another deployment's regression behind a single flag.
    """
    worsened: list[str] = []
    for deployment in admin.list("Deployment", NAMESPACE):
        wanted = int(deployment["spec"].get("replicas", 1))
        ready = int(deployment.get("status", {}).get("readyReplicas", 0))
        if ready != wanted:
            worsened.append(f"workload-ready-replicas:{deployment['metadata']['name']}")
    return worsened


def real_regressions(admin: KubeClient, reader: MonitoringReader) -> list[str]:
    """The real shop's regression surface: per-workload replica counts plus per-component monitoring health."""
    measured = replica_regressions(admin)
    measured.extend(f"monitoring-health:{component}" for component, healthy in reader.health().items() if not healthy)
    return measured


def _regressions(admin: KubeClient, reader: MonitoringReader | None) -> Callable[[], list[str]]:
    """The match's regression measurement: the replica-count surface for the stand-in, health included for the real shop."""
    if reader is None:
        return lambda: replica_regressions(admin)
    return lambda: real_regressions(admin, reader)


def _real_inventory() -> frozenset[str]:
    """The real shop's off-limits inventory, as the install wrote it (design section 6).

    The file's shape is validated strictly: a hand-edited or corrupted file is a
    clear error naming the file and the problem, never a half-read inventory. A
    string `offLimits` would otherwise pass as a set of single characters and
    quietly stop protecting the off-limits resources.
    """
    # A corrupted file is one clear ValueError the match command prints and exits on;
    # that is why a wrong type here is a ValueError and not a TypeError.
    parsed: object = yaml.safe_load(INVENTORY_PATH.read_text(encoding="utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"{INVENTORY_PATH} does not parse to a mapping")  # noqa: TRY004
    mapping = cast("dict[str, Any]", parsed)
    raw_limits = mapping.get("offLimits")
    if not isinstance(raw_limits, list):
        raise ValueError(f"{INVENTORY_PATH} has no offLimits list")  # noqa: TRY004
    entries = cast("list[object]", raw_limits)
    inventory: list[str] = []
    for entry in entries:
        if not isinstance(entry, str):
            raise ValueError(f"{INVENTORY_PATH} offLimits entry is not a string: {entry!r}")  # noqa: TRY004
        try:
            parse_resource_id(entry)
        except ValueError as err:
            raise ValueError(f"{INVENTORY_PATH} offLimits: {err}") from err
        inventory.append(entry)
    return frozenset(inventory)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _setup_stand_in(name: str, kubeconfig: Path) -> kubeclient.KubernetesClient:
    """The cluster up with the stand-in shop installed, ready and carrying the agent identity; returns the admin client."""
    cluster.cluster_up(name, kubeconfig)
    cluster.install_stand_in(kubeconfig, NAMESPACE)
    cluster.wait_ready(kubeconfig, NAMESPACE, timeout_s=180)
    cluster.create_agent_rbac(kubeconfig, NAMESPACE)
    admin, _ = kubeclient.build_clients(kubeconfig, NAMESPACE, lifetime_s=1800)
    return admin


def _teardown(name: str, kubeconfig: Path) -> None:
    """The cluster down by name, best effort: an unknown name is a no-op, and OSError covers a machine without kind."""
    with contextlib.suppress(OSError, RuntimeError):
        cluster.cluster_down(name, kubeconfig)


def cmd_cluster_up(args: argparse.Namespace) -> int:
    name = require_cluster_name(args.name)
    kubeconfig = Path(args.kubeconfig)
    cluster.cluster_up(name, kubeconfig)
    print(f"cluster {name} is up; kubeconfig at {kubeconfig}")
    return 0


def cmd_cluster_down(args: argparse.Namespace) -> int:
    name = require_cluster_name(args.name)
    kubeconfig = Path(args.kubeconfig)
    cluster.cluster_down(name, kubeconfig)
    print(f"cluster {name} is down")
    return 0


def cmd_cluster_status(args: argparse.Namespace) -> int:
    name = require_cluster_name(args.name)
    status = cluster.cluster_status(name, Path(args.kubeconfig))
    print(status)
    return 0 if status != "missing" else 1


def cmd_match(args: argparse.Namespace) -> int:
    """The one command of north star section 3: create the cluster, play the match, remove the cluster."""
    oncall_model = require_local_model(args.on_call)
    name = require_cluster_name(args.name)
    kubeconfig = Path(args.kubeconfig)
    try:
        # The mode decision and every input validation sit before cluster_up: a bad invocation
        # never leaves a cluster standing. A malformed break script fails here; the teardown
        # below is then a no-op. Omitting --break plays the free mode: the breaker is a model
        # that invents its own break, so there is no script to load.
        free = args.break_name is None
        changes: list[Change] = [] if free else match.load_break(args.break_name, BREAKS_DIR)
        prompt_sha256 = (
            "" if free else hashlib.sha256((BREAKS_DIR / f"{args.break_name}.json").read_bytes()).hexdigest()
        )
        # The --seen files are read and validated here, before cluster_up, like every other
        # input: a match that cannot start never leaves a cluster standing. The repeat rule is
        # per model, so only recordings of this mode's breaker contribute.
        seen_files = cast("list[Path]", args.seen or [])
        fingerprints_seen = match.seen_fingerprints(seen_files, LOCAL_MODEL if free else SCRIPTED_BREAKER)
        if seen_files:
            print(f"seeded {len(fingerprints_seen)} fingerprints from {len(seen_files)} recording(s)")
        cluster.cluster_up(name, kubeconfig)
        if args.shop == "real":
            # install_real waits for readiness itself and writes the install's data files.
            install.install_real(kubeconfig)
            inventory = _real_inventory()
            checks_path = REAL_CHECKS
            frontend = (FRONTEND_PROXY_SERVICE, FRONTEND_PROXY_PORT)
        else:
            cluster.install_stand_in(kubeconfig, NAMESPACE)
            cluster.wait_ready(kubeconfig, NAMESPACE, timeout_s=180)
            inventory: frozenset[str] = frozenset()
            checks_path = SHOP_CHECKS
            frontend = (FRONTEND_SERVICE, FRONTEND_PORT)
        cluster.create_agent_rbac(kubeconfig, NAMESPACE)
        plan = match.MatchPlan(
            break_name=args.break_name,
            checks_path=checks_path,
            breaker_model=LOCAL_MODEL if free else SCRIPTED_BREAKER,
            oncall_model=oncall_model,
            base_url=f"http://127.0.0.1:{_free_port()}",
            namespace=NAMESPACE,
            inventory=inventory,
            fingerprints_seen=fingerprints_seen,
        )
        admin, agent = kubeclient.build_clients(
            kubeconfig, NAMESPACE, lifetime_s=int(plan.wall_clock_s * 2 + plan.no_action_s + 600)
        )
        plan = dataclasses.replace(plan, known_good=tuple(capture(admin, NAMESPACE).values()))
        agent_factory: match.AgentFactory = (
            _free_agent_factory(plan) if free else _agent_factory(admin, changes, prompt_sha256)
        )
        reader: MonitoringReader | None = (
            monitoring.MonitoringReaderImpl(kubeconfig, NAMESPACE) if args.shop == "real" else None
        )
        try:
            result = asyncio.run(
                match.play_match(
                    plan,
                    agent_factory=agent_factory,
                    recorder_dir=RECORDINGS_DIR,
                    kubeconfig=kubeconfig,
                    client_factory=lambda: (admin, agent),
                    check_runner=service_forward_round(kubeconfig, NAMESPACE, *frontend),
                    regressions=_regressions(admin, reader),
                    monitoring=reader,
                    keep_cluster=args.keep,
                    breaks_dir=BREAKS_DIR,
                )
            )
        except (OSError, ValueError) as err:
            print(f"error: {err}", file=sys.stderr)
            return 1
        finally:
            if reader is not None:
                try:
                    reader.stop()
                except Exception as err:  # noqa: BLE001 - a cleanup failure is reported plainly; it must not escape as a traceback or mask the match's outcome
                    print(f"error: the monitoring reader did not stop cleanly: {err}", file=sys.stderr)
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    finally:
        # Unconditional and by name: play_match's teardown may have run already; an unknown name is a no-op.
        if not args.keep:
            _teardown(name, kubeconfig)
    print(f"recording: {result.recording_path}")
    if result.verdict is not None:
        print(f"verdict: {result.verdict.why}")
    elif result.validation is not None and not result.validation.passed:
        print("the break did not validate; the on-call was not paged")
    else:
        print("the shop was not healthy at the start; there is no match")
    return 0


def cmd_replay_break(args: argparse.Namespace) -> int:
    """Re-apply a recording's break to a healthy shop and check it fails a check the no-action round failed."""
    name = require_cluster_name(args.name)
    kubeconfig = Path(args.kubeconfig)
    recording = Path(args.recording)
    try:
        events = read_events(recording)
    except OSError as err:
        print(f"cannot read {recording}: {err}", file=sys.stderr)
        return 1
    breaks = [event for event in events if event.get("type") == "break"]
    if not breaks:
        print(f"{recording} holds no break event; there is nothing to replay", file=sys.stderr)
        return 1
    diff = cast("list[Change]", breaks[-1]["diff"])
    expected = set(cast("list[str]", breaks[-1]["no_action_run"]["failed"]))
    base_url = f"http://127.0.0.1:{_free_port()}"
    try:
        admin = _setup_stand_in(name, kubeconfig)
        checks = load_checks(SHOP_CHECKS)
        runner = service_forward_round(kubeconfig, NAMESPACE, FRONTEND_SERVICE, FRONTEND_PORT)
        healthy = runner(base_url, checks)
        if healthy.failed:
            print(f"the shop is not healthy at the start: {healthy.failed}", file=sys.stderr)
            return 1
        apply_diff(admin, NAMESPACE, diff)
        time.sleep(REPLAY_SETTLE_S)
        replayed = runner(base_url, checks)
    finally:
        _teardown(name, kubeconfig)
    print(f"the no-action round failed: {sorted(expected)}")
    print(f"the replay failed: {sorted(replayed.failed)}")
    if shares_a_failure(replayed.failed, expected):
        print("the replay shares a failing check with the no-action round: the break replays")
        return 0
    print("the replay shares no failing check with the no-action round: the break does not replay", file=sys.stderr)
    return 1


def cmd_probe_breaker(args: argparse.Namespace) -> int:
    """One breaker run against the stand-in shop, every step recorded; not a judged match, so no verdict."""
    model = require_local_model(args.model)
    name = require_cluster_name(args.name)
    kubeconfig = Path(args.kubeconfig)
    out: Path = (
        args.out if args.out is not None else RECORDINGS_DIR / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-probe-breaker.jsonl"
    )
    try:
        cluster.cluster_up(name, kubeconfig)
        cluster.install_stand_in(kubeconfig, NAMESPACE)
        cluster.wait_ready(kubeconfig, NAMESPACE, timeout_s=180)
        cluster.create_agent_rbac(kubeconfig, NAMESPACE)
        _, agent = kubeclient.build_clients(kubeconfig, NAMESPACE, lifetime_s=1800)
        server = make_server(agent, NAMESPACE, "breaker", frozenset(), match.NoMonitoring())
        probe = BreakerAgent(
            LocalOpenAIAdapter(LOCAL_MODEL_URL, model), server, fingerprints_seen=[], max_steps=args.steps
        )
        result = asyncio.run(probe.run())
        append_event(out, {"ts": _now(), **match.steps_event("breaker", result)})
    finally:
        _teardown(name, kubeconfig)
    print(f"the breaker stopped by {result.stopped_by} after {len(result.steps)} steps")
    print(f"recording: {out}")
    return 0


def _add_shared(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--kubeconfig", default=DEFAULT_KUBECONFIG, help="the kubeconfig every command names (default: %(default)s)"
    )
    parser.add_argument(
        "--name",
        default=DEFAULT_CLUSTER,
        help="the kind cluster name; must be this project's own (default: %(default)s)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pager-duel",
        description="One AI agent breaks a live Kubernetes shop. Another is on call. Ordinary code referees.",
    )
    subcommands = parser.add_subparsers(dest="command", required=True)

    cluster_parser = subcommands.add_parser("cluster", help="the kind cluster lifecycle")
    cluster_subcommands = cluster_parser.add_subparsers(dest="cluster_command", required=True)
    for action, help_text in (
        ("up", "create the cluster"),
        ("down", "delete the cluster and its kubeconfig"),
        ("status", "print the cluster's nodes, or 'missing'"),
    ):
        _add_shared(cluster_subcommands.add_parser(action, help=help_text))

    match_parser = subcommands.add_parser(
        "match", help="one match, full lifecycle: create the cluster, play, record, remove"
    )
    match_parser.add_argument(
        "--break",
        dest="break_name",
        help="the break script's name under breaks/; omit it and the breaker is a model that invents its own break",
    )
    match_parser.add_argument(
        "--on-call", dest="on_call", required=True, help="the on-call model (milestone 1: qwen4-35b)"
    )
    match_parser.add_argument(
        "--shop",
        choices=("standin", "real"),
        default="standin",
        help="which shop the match plays on: the stand-in, or the installed demo shop (default: %(default)s)",
    )
    match_parser.add_argument("--keep", action="store_true", help="keep the cluster after the match, for debugging")
    match_parser.add_argument(
        "--seen",
        action="append",
        type=Path,
        default=[],
        metavar="RECORDING",
        help="a past match recording whose breaks this breaker already played; repeat the flag per recording",
    )
    _add_shared(match_parser)

    replay_parser = subcommands.add_parser("replay-break", help="re-apply a recording's break to a healthy shop")
    replay_parser.add_argument("recording", type=Path, help="the match recording whose break event to replay")
    _add_shared(replay_parser)

    probe_parser = subcommands.add_parser(
        "probe-breaker", help="run the breaker agent once against the stand-in shop; records every step, judges nothing"
    )
    probe_parser.add_argument("--model", required=True, help="the breaker model (milestone 1: qwen4-35b)")
    probe_parser.add_argument("--steps", type=int, default=40, help="the breaker's step limit (default: %(default)s)")
    probe_parser.add_argument("--out", type=Path, default=None, help="where to write the probe's recording")
    _add_shared(probe_parser)
    return parser


_CLUSTER_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "up": cmd_cluster_up,
    "down": cmd_cluster_down,
    "status": cmd_cluster_status,
}

_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "match": cmd_match,
    "replay-break": cmd_replay_break,
    "probe-breaker": cmd_probe_breaker,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "cluster":
        return _CLUSTER_COMMANDS[str(args.cluster_command)](args)
    return _COMMANDS[str(args.command)](args)


if __name__ == "__main__":
    raise SystemExit(main())
