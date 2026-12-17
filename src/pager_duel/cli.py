"""The command line: the kind cluster lifecycle, the one-command match, the replay and the breaker probe.

Any known model plays either side of a match: the two local models on a local server,
and the two hosted models on Anthropic's API behind `--hosted` and a `--cap` in USD.
The hosted sides' reservation is checked against the global spend ledger before any
cluster is touched, so a match that cannot start never leaves one standing.
`probe-breaker` stays local-only. Every cluster command names its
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
import math
import socket
import subprocess
import sys
import time
from collections.abc import Callable, Coroutine, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

import yaml
from mcp.server import Server

from pager_duel import cluster, install, kubeclient, match, monitoring, results, site, snapshot
from pager_duel.agents import AgentResult, BreakerAgent, OncallAgent, Step
from pager_duel.checks import Check, RoundResult, load_checks, run_round
from pager_duel.ledger import (
    ACCEPTED_BREAK_SCHEMA,
    BudgetLedger,
    KeyRing,
    RunLedger,
    RunPlan,
    break_key,
    match_key,
    parse_run_plan,
    read_keys,
)
from pager_duel.models import (
    KNOWN_MODELS,
    HostedAnthropicAdapter,
    LocalOpenAIAdapter,
    ModelAdapter,
    ModelCallError,
    ModelIdentityError,
    ModelSpec,
    Usage,
    resolve_model,
)
from pager_duel.recording import append_event, read_events
from pager_duel.referee import Validation, shares_a_failure
from pager_duel.resources import parse_resource_id
from pager_duel.snapshot import Change, apply_diff, capture
from pager_duel.tools import KubeClient, MonitoringReader, Side, make_server

LOCAL_MODEL = "qwen4-35b"
"""The local server's standard Qwen4: the shared card's model, and every free match's default breaker."""

LOCAL_MODEL_URL = "http://127.0.0.1:9932"

SECOND_LOCAL_MODEL = "gpt-oss-120b"
"""The second local model: too big to share the card, so it plays on the owner-started server `--model-url` names."""

HOSTED_MODELS = frozenset({"claude-opus-5-5", "claude-sonnet-5-5"})
"""The hosted models; `probe-breaker` refuses them by name, a match plays them behind `--hosted` and `--cap`."""

RESERVATION_USD: Mapping[str, float] = {"claude-opus-5-5": 1.60, "claude-sonnet-5-5": 0.80}
"""What one hosted side reserves before the match: twice the design section 12 per-side estimate
($0.80 Opus, $0.40 Sonnet), because a long match costs far more than the average one."""

DEFAULT_CLUSTER = "pager-duel"
DEFAULT_KUBECONFIG = ".cluster/kubeconfig"
NAMESPACE = "shop"
FRONTEND_SERVICE = "frontend"
FRONTEND_PORT = 8000
SCRIPTED_BREAKER = "scripted"
"""The breaker side of a scripted match is the break script, not a model."""

PREFLIGHT_PROMPT = "Reply with OK"
"""The one small user message the identity preflight sends each distinct local model (issue #87)."""

PREFLIGHT_TIMEOUT_S = 30.0
"""The probe's own HTTP timeout: a wrong or unreachable server must cost seconds, not the match's 300 s."""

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
    """`probe-breaker`'s gate: the probe plays the shared local server only; a name it cannot play is refused with the command that can."""
    if name in HOSTED_MODELS:
        raise SystemExit(
            f"{name} is a hosted model: probe-breaker plays the shared local server only. "
            f"To play {name} in a match, use `pager-duel match --on-call {name} --hosted --cap <USD>`."
        )
    if name != LOCAL_MODEL:
        raise SystemExit(
            f"probe-breaker accepts only the local model {LOCAL_MODEL}; {name!r} plays in `match`, not the probe."
        )
    return name


def _budget_ledger(cap_usd: float) -> BudgetLedger:
    """The one global spend ledger every hosted run reserves against and commits to; one file for every run."""
    return BudgetLedger(REPO_ROOT / ".runs" / "budget.db", cap_usd)


def _run_ledger_path(run_id: str) -> Path:
    """One run's state file: `.runs/<run-id>/state.db`, the home design section 13 names."""
    return REPO_ROOT / ".runs" / run_id / "state.db"


def _adapter_for(name: str, model_url: str | None, ring: KeyRing | None, budget: BudgetLedger | None) -> ModelAdapter:
    """One side's adapter from its registry name.

    A hosted side signs in through the key ring — the owner's first key now, the next on a
    sign-in failure — and enforces spend against the shared ledger; `gpt-oss-120b` plays on the
    owner-started server `--model-url` names (cmd_match's gate has required it before any cluster
    exists); the standard local model plays on the shared local server.
    """
    if resolve_model(name).hosted:
        if ring is None:
            raise ValueError("a hosted side needs the key ring built over the owner's key file")
        return HostedAnthropicAdapter(ring.current_key(), name, ring=ring, budget=budget)
    if name == SECOND_LOCAL_MODEL:
        if model_url is None:
            raise ValueError(f"{name} needs --model-url naming the owner-started model server's address")
        return LocalOpenAIAdapter(model_url, name)
    return LocalOpenAIAdapter(LOCAL_MODEL_URL, name)


def _preflight_local_models(names: Sequence[str], model_url: str | None) -> None:
    """One small call per distinct local model the plan will use, before any cluster exists (issue #87).

    A local server that answers as a different model than asked would otherwise play the whole
    match under the wrong name; the probe surfaces that — or a server that cannot answer at all —
    in seconds: one attempt per model, no retries, so a hung or failing server costs a single
    timeout at worst. The scripted breaker is skipped (it is not a model) and hosted models are
    not probed here: their identity is checked on every call and their spend is the ring's. The
    probe call is not recorded. A failed probe is a `SystemExit` naming the model and the server.
    """
    probed: set[tuple[str, str]] = set()
    for name in names:
        if name == SCRIPTED_BREAKER or resolve_model(name).hosted:
            continue
        url = model_url if name == SECOND_LOCAL_MODEL else LOCAL_MODEL_URL
        if url is None:
            raise SystemExit(f"{name} needs --model-url naming the owner-started model server's address")
        if (url, name) in probed:
            continue
        probed.add((url, name))
        adapter = LocalOpenAIAdapter(url, name, timeout_s=PREFLIGHT_TIMEOUT_S, max_retries=0)
        try:
            adapter.complete([{"role": "user", "content": PREFLIGHT_PROMPT}], [])
        except ModelIdentityError as err:
            raise SystemExit(f"{err} The match stops here, before any cluster is created.") from err
        except ModelCallError as err:
            raise SystemExit(f"the preflight call to {name} at {url} failed: {err}") from err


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


def _agent_factory(
    plan: match.MatchPlan,
    admin: kubeclient.KubernetesClient,
    changes: list[Change],
    prompt_sha256: str,
    model_url: str | None,
    ring: KeyRing | None,
    budget: BudgetLedger | None,
) -> match.AgentFactory:
    """The scripted match's agents: the breaker applies the script; the on-call is a real model, any known name."""

    def make(side: Side, model: str, server: Server[Any], alert: str) -> _ScriptAgent | OncallAgent:
        if side == "breaker":
            return _ScriptAgent(admin, NAMESPACE, changes, prompt_sha256)
        return OncallAgent(
            _adapter_for(model, model_url, ring, budget),
            server,
            alert=alert,
            max_steps=plan.oncall_max_steps,
            wall_clock_s=plan.wall_clock_s,
        )

    return make


def _free_agent_factory(
    plan: match.MatchPlan, model_url: str | None, ring: KeyRing | None, budget: BudgetLedger | None
) -> match.AgentFactory:
    """The free-breaker match's agents: the breaker is a real model inventing its own break;
    the on-call is a real model, exactly as the scripted match's on-call is.
    """

    def make(side: Side, model: str, server: Server[Any], alert: str) -> BreakerAgent | OncallAgent:
        if side == "breaker":
            return BreakerAgent(
                _adapter_for(plan.breaker_model, model_url, ring, budget),
                server,
                fingerprints_seen=sorted(plan.fingerprints_seen),
                max_steps=plan.breaker_max_steps,
                wall_clock_s=plan.wall_clock_s,
            )
        return OncallAgent(
            _adapter_for(model, model_url, ring, budget),
            server,
            alert=alert,
            max_steps=plan.oncall_max_steps,
            wall_clock_s=plan.wall_clock_s,
        )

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


def _model_gates(args: argparse.Namespace, free: bool) -> tuple[str, ModelSpec, BudgetLedger | None]:
    """Resolve both sides' models and pass the hosted gate and the reservation, all before cluster_up.

    Returns the breaker's model name (the scripted breaker's in scripted mode), the on-call
    spec and the reservation ledger (`None` when no side is hosted); every bad invocation is
    a `SystemExit` naming its flags, so a match that cannot start never leaves a cluster standing.
    """
    if not free and args.breaker_model is not None:
        raise SystemExit(
            "--breaker-model picks the breaker of a free match; --break plays the scripted breaker. "
            "Pass --breaker-model or --break, not both."
        )
    breaker_model = (
        (args.breaker_model if args.breaker_model is not None else LOCAL_MODEL) if free else SCRIPTED_BREAKER
    )
    try:
        oncall_spec = resolve_model(args.on_call)
        breaker_spec = resolve_model(breaker_model) if free else None
    except ValueError as err:
        raise SystemExit(str(err)) from err
    sides = [spec for spec in (breaker_spec, oncall_spec) if spec is not None]
    if any(spec.name == SECOND_LOCAL_MODEL for spec in sides) and args.model_url is None:
        raise SystemExit(f"{SECOND_LOCAL_MODEL} needs --model-url naming the owner-started model server's address")
    hosted_sides = [spec for spec in sides if spec.hosted]
    if not hosted_sides:
        return breaker_model, oncall_spec, None
    if not args.hosted:
        names = " and ".join(spec.name for spec in hosted_sides)
        raise SystemExit(f"{names} is a hosted model: a hosted side needs the --hosted flag and a --cap in USD")
    if args.cap is None:
        raise SystemExit("a hosted side needs the --hosted flag and a --cap in USD")
    if not math.isfinite(args.cap):
        raise SystemExit(f"--cap must be a finite number of USD, not {args.cap}")
    if args.cap <= 0:
        raise SystemExit(f"--cap must be a positive number of USD, not {args.cap}")
    reservation = sum(RESERVATION_USD[spec.name] for spec in hosted_sides)
    ledger = _budget_ledger(args.cap)
    if not ledger.fits(reservation):
        remaining = ledger.remaining_usd()
        ledger.close()
        raise SystemExit(
            f"the ${args.cap:.2f} cap cannot hold the ${reservation:.2f} reservation: ${remaining:.2f} remaining"
        )
    return breaker_model, oncall_spec, ledger


def _report_result(result: match.MatchResult, cap_usd: float, committed: float | None, remaining: float | None) -> None:
    """What the run ended with, as the operator sees it: the outcome line, then the spend report.

    A budget stop carries no verdict — the steps and the committed spend are the record. Every
    hosted run reports its real cost and what is left (design section 11); a run with no hosted
    side has no ledger and prints no spend line.
    """
    print(f"recording: {result.recording_path}")
    if result.stopped_by_budget:
        print("stopped by budget")
    elif result.verdict is not None:
        print(f"verdict: {result.verdict.why}")
    elif result.validation is not None and not result.validation.passed:
        print("the break did not validate; the on-call was not paged")
    else:
        print("the shop was not healthy at the start; there is no match")
    if committed is not None and remaining is not None:
        print(f"hosted spend committed: ${committed:.2f} of ${cap_usd:.2f} cap, ${remaining:.2f} remaining")


@dataclasses.dataclass(slots=True)
class _ShopEnv:
    """What one match's play needs from the cluster the helper brought up."""

    admin: KubeClient
    agent: KubeClient
    reader: MonitoringReader | None
    check_runner: Callable[[str, tuple[Check, ...]], RoundResult]
    regressions: Callable[[], list[str]]


def _play_one[
    Played: match.MatchResult | match.Invention,
](
    *,
    name: str,
    kubeconfig: Path,
    shop: str,
    plan: match.MatchPlan,
    make_factory: Callable[[match.MatchPlan, kubeclient.KubernetesClient], match.AgentFactory],
    play: Callable[[match.MatchPlan, match.AgentFactory, _ShopEnv], Coroutine[Any, Any, Played]],
) -> Played:
    """One match on one cluster: up, install the shop, hand the play its clients — the lifecycle
    `match` and `run` share.

    The caller owns the cluster's teardown (by name, best effort, as it always has) and the
    play call's error handling; the helper stops the monitoring reader on every exit. `make_factory`
    builds the match's agents from the plan and the admin client; `play` is the engine entry point,
    given the shop it runs on.
    """
    cluster.cluster_up(name, kubeconfig)
    if shop == "real":
        # install_real waits for readiness itself and writes the install's data files.
        install.install_real(kubeconfig)
        inventory: frozenset[str] = _real_inventory()
        checks_path = REAL_CHECKS
        frontend = (FRONTEND_PROXY_SERVICE, FRONTEND_PROXY_PORT)
    else:
        cluster.install_stand_in(kubeconfig, NAMESPACE)
        cluster.wait_ready(kubeconfig, NAMESPACE, timeout_s=180)
        inventory = frozenset()
        checks_path = SHOP_CHECKS
        frontend = (FRONTEND_SERVICE, FRONTEND_PORT)
    cluster.create_agent_rbac(kubeconfig, NAMESPACE)
    plan = dataclasses.replace(plan, checks_path=checks_path, inventory=inventory)
    admin, agent = kubeclient.build_clients(
        kubeconfig, NAMESPACE, lifetime_s=int(plan.wall_clock_s * 2 + plan.no_action_s + 600)
    )
    plan = dataclasses.replace(plan, known_good=tuple(capture(admin, NAMESPACE).values()))
    agent_factory = make_factory(plan, admin)
    reader: MonitoringReader | None = monitoring.MonitoringReaderImpl(kubeconfig, NAMESPACE) if shop == "real" else None
    try:
        return asyncio.run(
            play(
                plan,
                agent_factory,
                _ShopEnv(
                    admin,
                    agent,
                    reader,
                    service_forward_round(kubeconfig, NAMESPACE, *frontend),
                    _regressions(admin, reader),
                ),
            )
        )
    finally:
        if reader is not None:
            try:
                reader.stop()
            except Exception as err:  # noqa: BLE001 - a cleanup failure is reported plainly; it must not escape as a traceback or mask the match's outcome
                print(f"error: the monitoring reader did not stop cleanly: {err}", file=sys.stderr)


def cmd_match(args: argparse.Namespace) -> int:
    """The one command of north star section 3: create the cluster, play the match, remove the cluster."""
    free = args.break_name is None
    name = require_cluster_name(args.name)
    breaker_model, oncall_spec, ledger = _model_gates(args, free)
    kubeconfig = Path(args.kubeconfig)
    committed: float | None = None
    remaining: float | None = None
    try:
        # The key ring is built here, before cluster_up: a missing or empty key file is a clean
        # refusal, never a wasted cluster cycle and never a traceback (the ValueError prints below).
        ring: KeyRing | None = KeyRing(read_keys(), ledger) if ledger is not None else None
        # A malformed break script fails here, before cluster_up; the teardown
        # below is then a no-op. Omitting --break plays the free mode: the breaker is a model
        # that invents its own break, so there is no script to load.
        changes: list[Change] = [] if free else match.load_break(args.break_name, BREAKS_DIR)
        prompt_sha256 = (
            "" if free else hashlib.sha256((BREAKS_DIR / f"{args.break_name}.json").read_bytes()).hexdigest()
        )
        # The --seen files are read and validated here, before cluster_up, like every other
        # input: a match that cannot start never leaves a cluster standing. The repeat rule is
        # per model, so only recordings of this mode's breaker contribute.
        seen_files = cast("list[Path]", args.seen or [])
        fingerprints_seen = match.seen_fingerprints(seen_files, breaker_model)
        if seen_files:
            print(f"seeded {len(fingerprints_seen)} fingerprints from {len(seen_files)} recording(s)")
        plan = match.MatchPlan(
            break_name=args.break_name,
            checks_path=SHOP_CHECKS,  # the helper replaces it once the shop is up
            breaker_model=breaker_model,
            oncall_model=oncall_spec.name,
            base_url=f"http://127.0.0.1:{_free_port()}",
            namespace=NAMESPACE,
            inventory=frozenset(),  # the helper replaces it once the shop is up
            fingerprints_seen=fingerprints_seen,
        )

        def make_factory(played: match.MatchPlan, admin: kubeclient.KubernetesClient) -> match.AgentFactory:
            return (
                _free_agent_factory(played, args.model_url, ring, ledger)
                if free
                else _agent_factory(played, admin, changes, prompt_sha256, args.model_url, ring, ledger)
            )

        def play(
            played: match.MatchPlan, agent_factory: match.AgentFactory, env: _ShopEnv
        ) -> Coroutine[Any, Any, match.MatchResult]:
            return match.play_match(
                played,
                agent_factory=agent_factory,
                recorder_dir=RECORDINGS_DIR,
                kubeconfig=kubeconfig,
                client_factory=lambda: (env.admin, env.agent),
                check_runner=env.check_runner,
                regressions=env.regressions,
                monitoring=env.reader,
                keep_cluster=args.keep,
                breaks_dir=BREAKS_DIR,
            )

        # The identity preflight (issue #87): one small call per distinct local model the match
        # will use, before _play_one brings a cluster up — a wrong server costs seconds here.
        _preflight_local_models([breaker_model, oncall_spec.name], args.model_url)

        try:
            result = _play_one(
                name=name,
                kubeconfig=kubeconfig,
                shop=args.shop,
                plan=plan,
                make_factory=make_factory,
                play=play,
            )
        except (ModelCallError, ModelIdentityError, OSError, ValueError) as err:
            # Every hosted key failing surfaces here as a clean error: the run pauses with an
            # error, never skips a match silently, and no key material ever reaches this line.
            print(f"error: {err}", file=sys.stderr)
            return 1
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    finally:
        # Unconditional and by name: play_match's teardown may have run already; an unknown name is a no-op.
        if not args.keep:
            _teardown(name, kubeconfig)
        # The ledger closes on every exit path — error or success — so no run leaves its
        # database connection open. The committed total is read before the close.
        if ledger is not None:
            committed = ledger.committed_usd()
            remaining = ledger.remaining_usd()
            ledger.close()
    _report_result(result, args.cap, committed, remaining)
    return 0


@dataclasses.dataclass(slots=True)
class _Entry:
    """One break of a run's grid: a free break to invent once and replay, or a script to play per on-call."""

    label: str
    """The break's ledger identity: `free-<j>` for the j-th free entry, the script's name otherwise."""

    free: bool
    breaker_model: str
    """The assigned breaker of a free entry, or `scripted`: the script is a scripted match's breaker side."""

    breaker_spec: ModelSpec | None
    oncall_specs: list[ModelSpec]
    changes: list[Change]
    prompt_sha256: str = ""

    def hosted_specs(self) -> list[ModelSpec]:
        """The entry's hosted sides, each counted once: the breaker of a free entry, every on-call."""
        sides = ([] if self.breaker_spec is None else [self.breaker_spec]) + self.oncall_specs
        return [spec for spec in sides if spec.hosted]


@dataclasses.dataclass(slots=True)
class _EntryRecordings:
    """One entry's recording paths, composed before any cluster exists (ruling R4).

    The run composes every name: the invention's `<stamp>-<label>.jsonl` and each on-call's
    `<stamp>-<label>-<oncall>.jsonl`, scripted matches included. A scripted name is handed to
    `play_match`, which writes what it is given instead of naming at play time (issue #72).
    """

    per_oncall: list[Path]
    invention: Path | None = None


def _refuse_duplicate_breaks(breaks: list[str]) -> None:
    """A repeated break entry would share one ledger key with its twin and be silently skipped.

    `free` repeats are exempt: a free entry's label is composed from its position (`free-0`,
    `free-1`, ...), so no two free entries ever share a ledger key.
    """
    named = [entry for entry in breaks if entry != "free"]
    if len(set(named)) != len(named):
        raise ValueError(
            "The plan file's breaks list has a duplicate entry: every entry needs its own ledger "
            "key, and a repeat would silently skip the second match."
        )


def _refuse_colliding_labels(entries: list[_Entry]) -> None:
    """Two entries composing one label would hand two matches one recording file, merging them:
    a break script named like a free entry's position is the reachable case."""
    labels = [entry.label for entry in entries]
    if len(set(labels)) != len(labels):
        duplicate = next(label for label in labels if labels.count(label) > 1)
        raise ValueError(
            f"Two breaks compose the label {duplicate!r}: a script named like a free entry's "
            "position would hand both matches one recording file, merging them. "
            "Rename the script or drop it from the plan."
        )


def _run_entries(run_plan: RunPlan, args: argparse.Namespace) -> list[_Entry]:
    """The run's grid, validated whole before any cluster exists.

    A pipe in a break entry or a model name, an unknown model, a duplicate break entry, two
    entries composing one label, a missing or malformed break script, a hosted side without its
    flag: all refused here, because a run that cannot start never leaves a cluster standing. The error types are
    deliberate: plan content is a `ValueError` naming the file's entry or key; the command's
    own gates are a `SystemExit` naming the flag or the plan key, the same shape `cmd_match`
    uses.
    """
    _refuse_duplicate_breaks(run_plan.breaks)
    for name in [*run_plan.breaker_models, *run_plan.oncall_models]:
        if "|" in name:
            raise ValueError(
                f"The plan file's model name {name!r} contains '|': ledger keys are pipe-separated, "
                "so a model name cannot carry one."
            )
    breaker_specs = [resolve_model(name) for name in run_plan.breaker_models]
    oncall_specs = [resolve_model(name) for name in run_plan.oncall_models]
    if not breaker_specs:
        raise ValueError("The plan file has no breaker_models: a free break needs one model to invent it.")
    if not oncall_specs:
        raise ValueError("The plan file has no oncall_models: no match would face an on-call.")
    hosted = [spec for spec in [*breaker_specs, *oncall_specs] if spec.hosted]
    if hosted and not args.hosted:
        names = " and ".join(spec.name for spec in hosted)
        raise SystemExit(
            f"{names} is a hosted model: a hosted side needs the --hosted flag; the plan file's cap_usd is the cap in USD"
        )
    if hosted and run_plan.cap_usd <= 0:
        raise SystemExit(f"The plan file's cap_usd must be a positive number of USD, not {run_plan.cap_usd}")
    if any(spec.name == SECOND_LOCAL_MODEL for spec in [*breaker_specs, *oncall_specs]) and args.model_url is None:
        raise SystemExit(f"{SECOND_LOCAL_MODEL} needs --model-url naming the owner-started model server's address")

    entries: list[_Entry] = []
    free_count = 0
    for entry in run_plan.breaks:
        if "|" in entry:
            raise ValueError(
                f"The plan file's breaks entry {entry!r} contains '|': ledger keys are pipe-separated, "
                "so a break label cannot carry one."
            )
        if entry == "free":
            breaker = breaker_specs[free_count % len(breaker_specs)]
            entries.append(
                _Entry(
                    label=f"free-{free_count}",
                    free=True,
                    breaker_model=breaker.name,
                    breaker_spec=breaker,
                    oncall_specs=list(oncall_specs),
                    changes=[],
                )
            )
            free_count += 1
            continue
        script = BREAKS_DIR / f"{entry}.json"
        if not script.is_file():
            # A missing script is a named error here, never a FileNotFoundError from deep
            # inside the play: the run validates every entry before any cluster exists.
            raise ValueError(f"The plan file names break {entry!r}, but {script} does not exist.")
        entries.append(
            _Entry(
                label=entry,
                free=False,
                breaker_model=SCRIPTED_BREAKER,
                breaker_spec=None,
                oncall_specs=list(oncall_specs),
                changes=match.load_break(entry, BREAKS_DIR),
                prompt_sha256=hashlib.sha256(script.read_bytes()).hexdigest(),
            )
        )
    _refuse_colliding_labels(entries)
    return entries


def _run_recordings(entries: Sequence[_Entry], recordings_dir: Path, stamp: str) -> list[_EntryRecordings]:
    """Every recording name of the run, composed from one stamp so the names cannot collide.

    The invention is `<stamp>-<label>.jsonl`; each replay and each scripted match's recording is
    `<stamp>-<label>-<oncall>.jsonl`, so two on-call models never share a file. A scripted
    match's name is the one `play_match` writes: the run composes it and hands it over, so the
    name checked before the cluster is the name recorded (issue #72).
    """
    per_entry: list[_EntryRecordings] = []
    for entry in entries:
        if entry.free:
            per_entry.append(
                _EntryRecordings(
                    invention=recordings_dir / f"{stamp}-{entry.label}.jsonl",
                    per_oncall=[
                        recordings_dir / f"{stamp}-{entry.label}-{spec.name}.jsonl" for spec in entry.oncall_specs
                    ],
                )
            )
        else:
            per_entry.append(
                _EntryRecordings(
                    per_oncall=[
                        recordings_dir / f"{stamp}-{entry.label}-{spec.name}.jsonl" for spec in entry.oncall_specs
                    ],
                )
            )
    return per_entry


def _invention_payload(invention: match.Invention) -> dict[str, Any]:
    """The break as a resumed run needs it to replay without inventing again (issue #42).

    The diff and the event ride exactly as JSON will write them — the Changes' pairs as
    lists — the canonical form a rebuild compares like with like.
    """
    return {
        "diff": invention.diff,
        "alert": invention.alert,
        "validation": {
            "passed": invention.validation.passed,
            "rules": invention.validation.rules,
            "repeats": invention.validation.repeats,
        },
        "event": invention.event,
        "repeats": invention.repeats,
        "recording": str(invention.recording),
    }


def _rebuild_invention(document: dict[str, Any]) -> match.Invention:
    """The Invention a stored accepted-break document describes.

    The document's `"break"` payload is taken as canonical: its round-tripped lists go
    straight into the replay, the same normalisation the recordings go through.
    """
    validation = cast("dict[str, Any]", document["validation"])
    return match.Invention(
        diff=cast("list[Change]", document["diff"]),
        alert=cast("str | None", document["alert"]),
        validation=Validation(
            passed=bool(validation["passed"]),
            rules=cast("dict[str, bool]", validation["rules"]),
            repeats=bool(validation["repeats"]),
        ),
        event=cast("dict[str, Any] | None", document["event"]),
        repeats=bool(document["repeats"]),
        recording=Path(str(document["recording"])),
    )


@dataclasses.dataclass(slots=True)
class _RunContext:
    """What a run's matches share: the plan, the two ledgers, the key ring and the cluster."""

    args: argparse.Namespace
    run_plan: RunPlan
    run_ledger: RunLedger
    budget: BudgetLedger | None
    ring: KeyRing | None
    kubeconfig: Path
    name: str


def _fits_reservation(ctx: _RunContext, specs: Sequence[ModelSpec]) -> bool:
    """Whether the run's budget still holds these sides' reservation; no hosted side always fits."""
    reservation = sum(RESERVATION_USD[spec.name] for spec in specs if spec.hosted)
    return reservation == 0 or (ctx.budget is not None and ctx.budget.fits(reservation))


def _match_plan(entry: _Entry, oncall_model: str, ctx: _RunContext) -> match.MatchPlan:
    """One match's plan: the entry's break and breaker, the on-call's name, the run's seeds.

    The checks path, inventory and known-good manifests ride from the lifecycle helper once
    the shop is up. The fingerprints seed from the plan's seen files plus the run's own
    recordings directory, read at match time because the directory grows during the run.
    """
    return match.MatchPlan(
        break_name=None if entry.free else entry.label,
        checks_path=SHOP_CHECKS,  # the helper replaces it once the shop is up
        breaker_model=entry.breaker_model,
        oncall_model=oncall_model,
        base_url=f"http://127.0.0.1:{_free_port()}",
        namespace=NAMESPACE,
        inventory=frozenset(),  # the helper replaces it once the shop is up
        fingerprints_seen=match.seen_fingerprints(
            [*ctx.run_plan.seen, *sorted(ctx.run_plan.recordings_dir.glob("*.jsonl"))],
            entry.breaker_model,
        ),
    )


def _run_one_match(
    entry: _Entry,
    ctx: _RunContext,
    spec: ModelSpec,
    plan: match.MatchPlan,
    make_factory: Callable[[match.MatchPlan, kubeclient.KubernetesClient], match.AgentFactory],
    play: Callable[[match.MatchPlan, match.AgentFactory, _ShopEnv], Coroutine[Any, Any, match.MatchResult]],
) -> str:
    """One planned match on one cluster: the done skip, the reservation, the play and the mark.

    Returns "next", "pause" or "stop" — what the run does after this match. A match that
    raises is marked interrupted and stops the run; a budget stop is marked interrupted and
    pauses it, so a resumed run replays the match from scratch.
    """
    key = match_key(entry.label, entry.breaker_model, spec.name)
    if ctx.run_ledger.status(key) == "done":
        print(f"skip {key} (done)")
        return "next"
    if not _fits_reservation(ctx, [spec]):
        print("the run pauses: the next match's reservation no longer fits the cap; resume with the same plan")
        return "pause"
    try:
        result = _play_one(
            name=ctx.name,
            kubeconfig=ctx.kubeconfig,
            shop=ctx.run_plan.shop,
            plan=plan,
            make_factory=make_factory,
            play=play,
        )
    except (ModelCallError, ModelIdentityError, OSError, ValueError, RuntimeError) as err:
        # Every hosted key failing, a wrong-model answer, and every cluster-lifecycle failure,
        # surfaces here as a clean error: the match is marked interrupted, the run stops, and no
        # key material ever reaches this line.
        ctx.run_ledger.mark_interrupted(key)
        print(f"error: {err}", file=sys.stderr)
        return "stop"
    finally:
        _teardown(ctx.name, ctx.kubeconfig)
    if result.stopped_by_budget:
        ctx.run_ledger.mark_interrupted(key)
        print("stopped by budget: the match is marked interrupted; the run pauses — resume with the same plan")
        return "pause"
    ctx.run_ledger.mark_done(key, str(result.recording_path))
    return "next"


def _get_invention(ctx: _RunContext, entry: _Entry, invention_recording: Path) -> tuple[match.Invention | None, str]:
    """The entry's accepted break: rebuilt from the run ledger when the invention is done, else invented.

    Returns the Invention with "play" when the replays should run, `None` with "next" when
    the entry is judged over — a rejected break, or a shop that never warmed up — and
    "pause"/"stop" when the run ends here. A done key with no payload, or one whose schema
    the reader does not know, invents again: the gap is never trusted (issue #42).
    """
    key = break_key(entry.label, entry.breaker_model)
    if ctx.run_ledger.status(key) == "done":
        document = ctx.run_ledger.accepted_break(key)
        stored = (
            document.get("break") if document is not None and document.get("schema") == ACCEPTED_BREAK_SCHEMA else None
        )
        if isinstance(stored, dict):
            invention = _rebuild_invention(cast("dict[str, Any]", stored))
            if invention.validation.passed and invention.event is not None and invention.alert is not None:
                return invention, "play"
            print(f"the break {entry.label} did not validate; its on-call matches are not played")
            return None, "next"
    if entry.breaker_spec is not None and not _fits_reservation(ctx, [entry.breaker_spec]):
        print("the run pauses: the invention's reservation no longer fits the cap; resume with the same plan")
        return None, "pause"
    # The invention's match event names the first on-call model; the break pages every one.
    plan = _match_plan(entry, entry.oncall_specs[0].name, ctx)

    def make_factory(played: match.MatchPlan, _admin: kubeclient.KubernetesClient) -> match.AgentFactory:
        return _free_agent_factory(played, ctx.args.model_url, ctx.ring, ctx.budget)

    def play(
        played: match.MatchPlan, agent_factory: match.AgentFactory, env: _ShopEnv
    ) -> Coroutine[Any, Any, match.Invention]:
        return match.invent_break(
            played,
            break_label=entry.label,
            recording=invention_recording,
            agent_factory=agent_factory,
            kubeconfig=ctx.kubeconfig,
            monitoring=env.reader,
            client_factory=lambda: (env.admin, env.agent),
            check_runner=env.check_runner,
        )

    try:
        invented = _play_one(
            name=ctx.name,
            kubeconfig=ctx.kubeconfig,
            shop=ctx.run_plan.shop,
            plan=plan,
            make_factory=make_factory,
            play=play,
        )
    except (ModelCallError, ModelIdentityError, OSError, ValueError, RuntimeError) as err:
        ctx.run_ledger.mark_interrupted(key)
        print(f"error: {err}", file=sys.stderr)
        return None, "stop"
    finally:
        _teardown(ctx.name, ctx.kubeconfig)
    if invented.stopped_by_budget:
        ctx.run_ledger.mark_interrupted(key)
        print("stopped by budget: the invention is marked interrupted; the run pauses — resume with the same plan")
        return None, "pause"
    if invented.event is None:
        # A shop that never warmed up invented nothing: no break was measured, so the entry
        # is not judged — a resumed run retries the invention.
        ctx.run_ledger.mark_interrupted(key)
        print(f"the shop never warmed up for {entry.label}; the invention is marked interrupted")
        return None, "next"
    # The payload is saved BEFORE the done mark, so a resumed run that finds the mark always
    # finds the break (save_accepted_break's obligation).
    ctx.run_ledger.save_accepted_break(key, _invention_payload(invented))
    ctx.run_ledger.mark_done(key, str(invented.recording))
    if not invented.validation.passed:
        # A rejected break or a repeat is sent to nobody (issue #42): the verdict is recorded,
        # and the entry's on-call matches are not played.
        print(f"the break {entry.label} did not validate; its on-call matches are not played")
        return None, "next"
    return invented, "play"


def _run_scripted_match(entry: _Entry, ctx: _RunContext, spec: ModelSpec, recording: Path) -> str:
    """One scripted match: the break script applied as the breaker side, played for one on-call model."""
    plan = _match_plan(entry, spec.name, ctx)

    def make_factory(played: match.MatchPlan, admin: kubeclient.KubernetesClient) -> match.AgentFactory:
        return _agent_factory(
            played, admin, entry.changes, entry.prompt_sha256, ctx.args.model_url, ctx.ring, ctx.budget
        )

    def play(
        played: match.MatchPlan, agent_factory: match.AgentFactory, env: _ShopEnv
    ) -> Coroutine[Any, Any, match.MatchResult]:
        return match.play_match(
            played,
            agent_factory=agent_factory,
            recorder_dir=ctx.run_plan.recordings_dir,
            recording=recording,
            kubeconfig=ctx.kubeconfig,
            client_factory=lambda: (env.admin, env.agent),
            check_runner=env.check_runner,
            regressions=env.regressions,
            monitoring=env.reader,
            breaks_dir=BREAKS_DIR,
        )

    return _run_one_match(entry, ctx, spec, plan, make_factory, play)


def _run_replay_match(
    entry: _Entry, ctx: _RunContext, spec: ModelSpec, recording: Path, invention: match.Invention
) -> str:
    """One replayed match: the accepted break applied to a fresh healthy shop, no breaker plays."""
    plan = _match_plan(entry, spec.name, ctx)

    def make_factory(played: match.MatchPlan, _admin: kubeclient.KubernetesClient) -> match.AgentFactory:
        # The replay never plays a breaker; the factory's on-call side is the whole match.
        return _free_agent_factory(played, ctx.args.model_url, ctx.ring, ctx.budget)

    def play(
        played: match.MatchPlan, agent_factory: match.AgentFactory, env: _ShopEnv
    ) -> Coroutine[Any, Any, match.MatchResult]:
        return match.play_replayed_match(
            played,
            recording=recording,
            invention=invention,
            agent_factory=agent_factory,
            kubeconfig=ctx.kubeconfig,
            regressions=env.regressions,
            monitoring=env.reader,
            client_factory=lambda: (env.admin, env.agent),
            check_runner=env.check_runner,
        )

    return _run_one_match(entry, ctx, spec, plan, make_factory, play)


def _run_entry(entry: _Entry, ctx: _RunContext, recordings: _EntryRecordings) -> str:
    """One grid entry: a free break invented once and replayed for every on-call model, or a
    script played once per on-call model. Returns "next", "pause" or "stop"."""
    if not entry.free:
        for position, spec in enumerate(entry.oncall_specs):
            outcome = _run_scripted_match(entry, ctx, spec, recordings.per_oncall[position])
            if outcome != "next":
                return outcome
        return "next"

    invention, outcome = _get_invention(ctx, entry, cast("Path", recordings.invention))
    if outcome != "play":
        return outcome
    if invention is None:
        # "play" always carries the accepted break; this is pyright's, not the run's.
        return "next"
    for position, spec in enumerate(entry.oncall_specs):
        outcome = _run_replay_match(entry, ctx, spec, recordings.per_oncall[position], invention)
        if outcome != "next":
            return outcome
    return "next"


def _valid_run_id(args: argparse.Namespace, plan_path: Path) -> str:
    """The run's ledger name: `--run-id`, or the plan file's stem so resume works without it.

    A single path segment and nothing else — never a traversal out of `.runs/`. An invalid id
    is a `ValueError` naming the id the run actually resolved to.
    """
    run_id = args.run_id if args.run_id is not None else plan_path.stem
    if run_id in ("", ".", "..") or "/" in run_id or "\\" in run_id:
        raise ValueError(f"The run id {run_id!r} must be a single path segment.")
    return run_id


def _guard_plan_identity(run_ledger: RunLedger, run_id: str, plan_path: Path) -> None:
    """A run's free-break labels are positional, so an edited plan remaps the ledger's keys.

    The plan file's hash is stored when the run starts — before its first match — and checked
    on every resume: a changed plan is a new run, and a new run needs its own `--run-id`
    (issue #71). A ledger that holds marks but no hash predates plan identity: the plan it
    started with is unknowable, so refusing it fails closed instead of adopting the current
    file blindly.
    """
    plan_sha = hashlib.sha256(plan_path.read_bytes()).hexdigest()
    stored = run_ledger.plan_hash()
    if stored is None:
        if run_ledger.started():
            raise ValueError(
                f"The run {run_id!r} started before runs stored their plan's hash, so the plan "
                "it started with cannot be verified and this resume would adopt the current plan "
                "file blindly. Start a new run with --run-id, or finish the old one by hand."
            )
        run_ledger.store_plan_hash(plan_sha)
    elif stored != plan_sha:
        raise ValueError(
            f"The plan file {plan_path} has changed since run {run_id!r} started: its free-break "
            "labels name ledger keys positionally, so a resume would remap them. A new plan is a "
            "new run — pass --run-id to start one."
        )


def _existing_recording(recordings: Sequence[_EntryRecordings]) -> Path | None:
    """The first recording name that already exists, or None: a run never merges two matches."""
    for entry_recordings in recordings:
        for path in [entry_recordings.invention, *entry_recordings.per_oncall]:
            if path is not None and path.exists():
                return path
    return None


def _hosted_budget(run_plan: RunPlan, entries: Sequence[_Entry]) -> tuple[BudgetLedger | None, KeyRing | None]:
    """The run's hosted budget: the whole-run reservation against the global ledger, and the key ring.

    One breaker side counts per break — the invention's — and every on-call side counts once
    (issue #42). A cap that cannot hold the reservation is a `SystemExit` before any cluster;
    a missing key file is a `ValueError` the run prints and exits on.
    """
    hosted_sides = [spec for entry in entries for spec in entry.hosted_specs()]
    if not hosted_sides:
        return None, None
    reservation = sum(RESERVATION_USD[spec.name] for spec in hosted_sides)
    budget = _budget_ledger(run_plan.cap_usd)
    try:
        if not budget.fits(reservation):
            left = budget.remaining_usd()
            raise SystemExit(
                f"the ${run_plan.cap_usd:.2f} cap cannot hold the ${reservation:.2f} reservation: ${left:.2f} remaining"
            )
        # The key ring is built before cluster_up: a missing or empty key file is a clean
        # refusal, never a wasted cluster cycle.
        return budget, KeyRing(read_keys(), budget)
    except SystemExit, ValueError:
        budget.close()
        raise


def cmd_run(args: argparse.Namespace) -> int:
    """The resumable run: the plan's breaks against every on-call model, one cluster per match.

    Everything is validated before any cluster exists; every match is marked in the run
    ledger as it finishes, so a stopped run resumes from the same plan: done matches are
    skipped, interrupted ones replay from scratch, and an accepted break is reused, never
    invented again (issue #42). A budget stop pauses the run — exit 0 — and a match that
    raises stops it — exit 1.
    """
    try:
        run_plan = parse_run_plan(args.plan)
        entries = _run_entries(run_plan, args)
        run_id = _valid_run_id(args, args.plan)
    except ValueError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1

    name = require_cluster_name(run_plan.cluster)
    kubeconfig = Path(args.kubeconfig)

    # Every recording name is composed and checked before any cluster exists: the one-second
    # filename granularity must never silently merge two matches.
    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}"
    recordings = _run_recordings(entries, run_plan.recordings_dir, stamp)
    existing = _existing_recording(recordings)
    if existing is not None:
        print(f"error: the recording {existing} already exists; a run never merges two matches", file=sys.stderr)
        return 1

    run_ledger: RunLedger | None = None
    budget: BudgetLedger | None = None
    code = 0
    committed: float | None = None
    remaining: float | None = None
    try:
        run_ledger = RunLedger(_run_ledger_path(run_id))
        _guard_plan_identity(run_ledger, run_id, args.plan)
        budget, ring = _hosted_budget(run_plan, entries)
        ctx = _RunContext(args, run_plan, run_ledger, budget, ring, kubeconfig, name)
        # The identity preflight (issue #87): one small call per distinct local model the plan
        # will use, before the first cluster rises — a wrong server costs seconds here.
        _preflight_local_models([*run_plan.breaker_models, *run_plan.oncall_models], args.model_url)
        for entry, entry_recordings in zip(entries, recordings, strict=True):
            outcome = _run_entry(entry, ctx, entry_recordings)
            if outcome == "pause":
                break
            if outcome == "stop":
                code = 1
                break
    except (OSError, ValueError) as err:
        print(f"error: {err}", file=sys.stderr)
        code = 1
    finally:
        if run_ledger is not None:
            run_ledger.close()
        if budget is not None:
            committed = budget.committed_usd()
            remaining = budget.remaining_usd()
            budget.close()
    if code == 0 and committed is not None and remaining is not None:
        print(f"hosted spend committed: ${committed:.2f} of ${run_plan.cap_usd:.2f} cap, ${remaining:.2f} remaining")
    return code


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


def cmd_results(args: argparse.Namespace) -> int:
    """The results tables over the committed recordings: every match, then the model grid.
    Read-only, and no cluster settings needed."""
    summaries = results.summarize_recordings(Path(args.recordings))
    if not summaries:
        print("no recordings")
        return 0
    print(results.render_tables(summaries), end="")
    return 0


def cmd_site_export(args: argparse.Namespace) -> int:
    """The site's data: the committed recordings, exported as the static JSON the website
    reads. Read-only over `recordings/`; everything is written under `--out`."""
    written = site.export(Path(args.recordings), Path(args.out))
    print(f"wrote {len(written)} files under {args.out}")
    return 0


def cmd_site(args: argparse.Namespace) -> int:
    """The website's data, dispatched by subcommand like `cluster` is."""
    return _SITE_COMMANDS[str(args.site_command)](args)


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
        "--on-call",
        dest="on_call",
        required=True,
        metavar="MODEL",
        help=f"the on-call model; any known name: {', '.join(KNOWN_MODELS)}",
    )
    match_parser.add_argument(
        "--breaker-model",
        dest="breaker_model",
        default=None,
        metavar="MODEL",
        help="the free match's breaker model (default: qwen4-35b); refused together with --break",
    )
    match_parser.add_argument(
        "--hosted",
        action="store_true",
        help="turn hosted models on for this run; a hosted side also needs --cap in USD",
    )
    match_parser.add_argument(
        "--cap",
        type=float,
        default=None,
        metavar="USD",
        help="this run's spend cap in USD; required when any side is a hosted model",
    )
    match_parser.add_argument(
        "--model-url",
        dest="model_url",
        default=None,
        metavar="URL",
        help="the owner-started model server's address; required by gpt-oss-120b",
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

    run_parser = subcommands.add_parser(
        "run", help="a resumable run: the plan's breaks against every on-call model, one cluster per match"
    )
    run_parser.add_argument("--plan", required=True, type=Path, help="the run's plan file")
    run_parser.add_argument(
        "--run-id",
        dest="run_id",
        default=None,
        metavar="ID",
        help="the run's ledger name; defaults to the plan file's stem, so resume works without it",
    )
    run_parser.add_argument(
        "--hosted",
        action="store_true",
        help="turn hosted models on for this run; the plan states the cap",
    )
    run_parser.add_argument(
        "--model-url",
        dest="model_url",
        default=None,
        metavar="URL",
        help="the owner-started model server's address; required by gpt-oss-120b",
    )
    run_parser.add_argument(
        "--kubeconfig", default=DEFAULT_KUBECONFIG, help="the kubeconfig every command names (default: %(default)s)"
    )

    results_parser = subcommands.add_parser("results", help="tables with counts and margins of error, from recordings")
    results_parser.add_argument(
        "--recordings",
        type=Path,
        default=Path("recordings"),
        help="the recordings directory (default: %(default)s)",
    )

    site_parser = subcommands.add_parser("site", help="the website's data")
    site_subcommands = site_parser.add_subparsers(dest="site_command", required=True)
    export_parser = site_subcommands.add_parser("export", help="recordings to the static JSON the website reads")
    export_parser.add_argument(
        "--recordings", type=Path, default=Path("recordings"), help="the recordings directory (default: %(default)s)"
    )
    export_parser.add_argument(
        "--out", type=Path, default=Path("site/public/data"), help="where the JSON is written (default: %(default)s)"
    )

    probe_parser = subcommands.add_parser(
        "probe-breaker", help="run the breaker agent once against the stand-in shop; records every step, judges nothing"
    )
    probe_parser.add_argument(
        "--model", required=True, help="the breaker model (the probe plays only the shared local server, qwen4-35b)"
    )
    probe_parser.add_argument("--steps", type=int, default=40, help="the breaker's step limit (default: %(default)s)")
    probe_parser.add_argument("--out", type=Path, default=None, help="where to write the probe's recording")
    _add_shared(probe_parser)
    return parser


_CLUSTER_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "up": cmd_cluster_up,
    "down": cmd_cluster_down,
    "status": cmd_cluster_status,
}

_SITE_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "export": cmd_site_export,
}

_COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "match": cmd_match,
    "run": cmd_run,
    "replay-break": cmd_replay_break,
    "results": cmd_results,
    "site": cmd_site,
    "probe-breaker": cmd_probe_breaker,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "cluster":
        return _CLUSTER_COMMANDS[str(args.cluster_command)](args)
    return _COMMANDS[str(args.command)](args)


if __name__ == "__main__":
    raise SystemExit(main())
