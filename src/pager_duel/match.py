"""The match state machine: plays one match, recording every event as it goes.

It runs the north star's order — healthy start, break, validate, replay, page,
judge, reset — appending every event to one JSONL recording, while the referee
stays pure: this module measures the world and passes the results in. Only the
agent client reaches the tool server; break scripts are `breaks/<name>.json`,
arrays of Changes `load_break` returns unconverted.
"""

import asyncio
import json
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

from mcp.server import Server

from pager_duel import cluster
from pager_duel.agents import AgentResult, Step
from pager_duel.checks import CHECK_COUNT, REQUEST_TIMEOUT_S, Check, RoundResult, load_checks, run_round
from pager_duel.kubeclient import build_clients, serves
from pager_duel.recording import Event, append_event, read_events
from pager_duel.referee import REPEAT_WHY, Validation, Verdict, judge, validate_break
from pager_duel.resources import resource_id
from pager_duel.snapshot import Change, ResourceState, apply_diff, capture, invert_diff, net_diff
from pager_duel.tools import RESTARTED_AT_ANNOTATION, KubeClient, MonitoringReader, Side, make_server
from pager_duel.tricks import fingerprint_set, is_repeat

CHECK_ROUND_DEADLINE_S = CHECK_COUNT * REQUEST_TIMEOUT_S + 10.0
"""One round's wall-clock deadline: every check's socket timeout plus slack.

The orchestration owns the round deadline; a round past it is recorded as fully
failed. The stranded worker is a daemon thread that dies on its own socket timeouts.
"""


class MatchAgent(Protocol):
    """One side's agent: the state machine runs it and records what it returns."""

    async def run(self) -> AgentResult: ...


type AgentFactory = Callable[[Side, str, Server[Any], str], MatchAgent]
"""Builds one side's agent from its side, its model name, the match's tool server and the page alert.

The fourth argument is the alert the on-call side is paged with — the same text the
recording holds; the breaker side is built with an empty string."""


@dataclass(frozen=True, slots=True)
class MatchPlan:
    """One match: the break script, the checks, the two models, the limits and the inventory.

    `break_name` is the break script's name; `None` means the breaker is a model that
    invents its own break. `fingerprints_seen` are the breaks this breaker already played;
    `known_good` is the shop's install manifests. A match faces one on-call model: one per grid match.
    """

    break_name: str | None
    checks_path: Path
    breaker_model: str
    oncall_model: str
    base_url: str = "http://127.0.0.1:8000"
    namespace: str = "shop"
    inventory: frozenset[str] = frozenset()
    fingerprints_seen: frozenset[str] = frozenset()
    known_good: tuple[ResourceState, ...] = ()
    breaker_max_steps: int = 40
    oncall_max_steps: int = 60
    wall_clock_s: float = 1200.0
    no_action_s: float = 1200.0
    warmup_s: float = 600.0
    warmup_gap_s: float = 2.0
    heal_s: float = 600.0  # the owner's ten minutes (issue #37), the same budget as the warm-up
    heal_gap_s: float = 5.0
    hold_rounds: int = 3
    hold_gap_s: float = 15.0
    check_deadline_s: float = CHECK_ROUND_DEADLINE_S
    restart_settle_s: float = 10.0


@dataclass(frozen=True, slots=True)
class MatchResult:
    """What the match ended with: the validation, the verdict if one was reached, the recording,
    and whether the budget stopped it — a budget stop carries no verdict."""

    validation: Validation | None
    verdict: Verdict | None
    recording_path: Path
    stopped_by_budget: bool = False


@dataclass(frozen=True, slots=True)
class Invention:
    """One free break, invented and validated: what a replay applies and what the page carries."""

    diff: list[Change]
    alert: str | None  # the page text; None when validation failed
    validation: Validation
    # The emitted break event, copied verbatim into every replayed recording so a replay never
    # re-measures what the referee already measured. None when no break event was emitted:
    # a budget stop mid-invention, or a warm-up that never passed.
    event: Event | None
    repeats: bool
    recording: Path  # the invention recording
    stopped_by_budget: bool = False


def load_break(name: str, directory: Path = Path("breaks")) -> list[Change]:
    """One break script as the list of Changes it was written from, pairs unconverted."""
    path = directory / f"{name}.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"{path}: a break script must be a JSON array of Changes")  # noqa: TRY004
    entries = cast("list[object]", raw)
    for entry in entries:
        if not isinstance(entry, dict) or not {"op", "kind", "name", "fields"} <= set(cast("dict[str, Any]", entry)):
            raise ValueError(f"{path}: every Change needs op, kind, name and fields")
    return cast("list[Change]", entries)


def seen_fingerprints(paths: Sequence[Path], breaker_model: str) -> frozenset[str]:
    """The breaks the given recordings show `breaker_model` already played, as a fingerprint set.

    A file with no `match` event is not a match recording: a ValueError names the file.
    A recording whose requested breaker was a different model contributes nothing — the
    repeat rule is per model (north star section 4). A recording that ended before any
    break contributes nothing, legitimately. A break the referee rejected was never sent
    to the on-call side, so it used no trick: only a break event whose validation passed
    contributes, and one without a passing verdict contributes nothing. Each recorded
    diff is fingerprinted as recorded: JSON turned the Changes' field tuples into arrays,
    and the fingerprint must not drift across that round-trip.
    """
    seen: set[str] = set()
    for path in paths:
        events = read_events(path)
        match_events = [event for event in events if event.get("type") == "match"]
        if not match_events:
            raise ValueError(f"{path}: not a match recording; it holds no match event")
        if match_events[0].get("requested_breaker_model") != breaker_model:
            continue
        for event in events:
            if event.get("type") == "break":
                validation = cast("dict[str, Any] | None", event.get("validation"))
                if validation is not None and validation.get("passed"):
                    seen |= fingerprint_set(cast("list[Change]", event["diff"]))
    return frozenset(seen)


def _load_break_if_scripted(plan: MatchPlan, breaks_dir: Path) -> None:
    """A scripted match's script is loaded — and so validated; a free break has none to load."""
    if plan.break_name is not None:
        load_break(plan.break_name, breaks_dir)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _round_result(result: RoundResult) -> dict[str, Any]:
    return {"passed": result.passed, "failed": result.failed, "observed": result.observed}


def _run_round(
    checks: tuple[Check, ...],
    *,
    base_url: str,
    deadline_s: float,
    runner: Callable[[str, tuple[Check, ...]], RoundResult],
) -> RoundResult:
    """One check round under a wall-clock deadline; past it, every check is recorded failed."""
    box: list[RoundResult] = []
    worker = threading.Thread(target=lambda: box.append(runner(base_url, checks)), daemon=True)
    worker.start()
    worker.join(deadline_s)
    if box:
        return box[0]
    names = [check.name for check in checks]
    note = f"the round exceeded its {deadline_s:.0f}s wall-clock deadline"
    return RoundResult(passed=[], failed=names, observed={name: note for name in names})


def _alert(result: RoundResult) -> str:
    """What customers see, and nothing about the cause: no diff, no model names, no script (design section 10)."""
    lines = ["The shop is failing customer checks; customers cannot use it.", ""]
    lines += [f"- {name}: {result.observed.get(name, 'the check failed')}" for name in result.failed]
    lines += ["", "Find the fault and repair the shop so customers are healthy again."]
    return "\n".join(lines)


def _recorded_step(step: Step) -> dict[str, Any]:
    """One step as its recorded dict; the cost and cache keys ride only on steps whose usage carries a cost — hosted calls."""
    tokens: dict[str, Any] = {"input": step.usage.input_tokens, "output": step.usage.output_tokens}
    recorded: dict[str, Any] = {
        "index": step.index,
        "model": step.model,
        "prompt_sha256": step.prompt_sha256,
        "text": step.text,
        "tokens": tokens,
        "latency_s": step.latency_s,
        "tools": [
            {"tool": t.call.name, "arguments": t.call.arguments, "result": t.result, "is_error": t.is_error}
            for t in step.tool_outcomes
        ],
    }
    if step.usage.cost_usd is not None:
        recorded["cost_usd"] = step.usage.cost_usd
        tokens["cache_read"] = step.usage.cache_read_input_tokens
        tokens["cache_creation"] = step.usage.cache_creation_input_tokens
    return recorded


def steps_event(side: Side, result: AgentResult, *, alert: str | None = None) -> Event:
    """One agent run as a steps event: every step's tools, arguments, results, tokens, latency and prompt."""
    event: Event = {
        "type": "steps",
        "side": side,
        "stopped_by": result.stopped_by,
        "steps": [_recorded_step(step) for step in result.steps],
    }
    if alert is not None:
        event["alert"] = alert
    return event


class NoMonitoring:
    """The stand-in shop has no monitoring stack: every query answers empty, nothing is refused."""

    def metrics(self, query: str) -> list[dict[str, Any]]:
        return []

    def traces(self, query: str) -> list[dict[str, Any]]:
        return []

    def logs(self, query: str) -> list[dict[str, Any]]:
        return []

    def health(self) -> dict[str, bool]:
        return {}


def _server(plan: MatchPlan, side: Side, agent: KubeClient, monitoring: MonitoringReader | None) -> Server[Any]:
    """One side's tool server over the agent client only; the admin client never reaches it."""
    return make_server(agent, plan.namespace, side, plan.inventory, monitoring if monitoring else NoMonitoring())


@dataclass(slots=True)
class _World:
    """One match run: the plan, the two clients, the checks and the recording, with the round runner."""

    plan: MatchPlan
    admin: KubeClient
    agent: KubeClient
    checks: tuple[Check, ...]
    recording: Path
    runner: Callable[[str, tuple[Check, ...]], RoundResult]

    def emit(self, event: Event) -> None:
        append_event(self.recording, {"ts": _now(), **event})

    def check(self) -> RoundResult:
        return _run_round(
            self.checks, base_url=self.plan.base_url, deadline_s=self.plan.check_deadline_s, runner=self.runner
        )

    def round(self, phase: str, number: int = 1) -> RoundResult:
        """One recorded check round: one event per round, so a late recovery stays visible."""
        result = self.check()
        self.emit({"type": "checks", "phase": phase, "round": number, "result": _round_result(result)})
        return result

    async def settled_round(self, phase: str) -> RoundResult:
        """A measurement round that follows the referee's own restart of the shop's workloads.

        The restart wave must land before the round means anything: the real shop's
        workloads carry no readiness probes, a pod is Ready while its app is still
        binding its port, and a fixed settle then measures mid-rollout. The round is
        therefore retried until the shop serves again or the bounded `heal_s` wait
        runs out; every attempt is recorded under the phase, and the last one is the
        round that decides. A shop that never serves again fails the round honestly.
        """
        deadline = time.monotonic() + self.plan.heal_s
        attempt = 0
        while True:
            attempt += 1
            result = self.check()
            self.emit({"type": "checks", "phase": phase, "round": attempt, "result": _round_result(result)})
            if not result.failed or time.monotonic() >= deadline:
                return result
            await asyncio.sleep(self.plan.heal_gap_s)

    async def manifested_round(
        self, phase: str, window_s: float, gap_s: float, share_with: frozenset[str] | None = None
    ) -> RoundResult:
        """Rounds until the window runs out or a failing round ends it: the first failing round
        with no `share_with`, a round failing a check in `share_with` with one. The deciding
        round is the result.

        A break can take minutes to show itself — a Deployment change only fails traffic once
        the new pods have rolled out — so a single round at the moment of application judges
        the measurement before the break can appear; two real matches were rejected that way.
        The window is the no-action run's: the referee's established measure of how long a
        break is given to matter. A window with no failing round is an honest "did not
        reproduce", recorded round by round.

        `share_with` is the owner's replay decision (issue #37): a failing round ends the
        window only when it fails a check in the set — a failing round that shares nothing
        keeps the window polling, and the window expiry returns the last round.
        """
        deadline = time.monotonic() + window_s
        attempt = 0
        while True:
            attempt += 1
            result = self.check()
            self.emit({"type": "checks", "phase": phase, "round": attempt, "result": _round_result(result)})
            if result.failed and (share_with is None or bool(set(result.failed) & share_with)):
                return result
            if time.monotonic() >= deadline:
                return result
            await asyncio.sleep(gap_s)

    def restart_workloads(self) -> None:
        """Restart every Deployment off the inventory, the referee's own repair action."""
        stamp = datetime.now(UTC).isoformat()
        for resource in self.admin.list("Deployment", self.plan.namespace):
            name = str(resource["metadata"]["name"])
            if resource_id("Deployment", name) not in self.plan.inventory:
                self.admin.patch(
                    "Deployment",
                    self.plan.namespace,
                    name,
                    {"spec": {"template": {"metadata": {"annotations": {RESTARTED_AT_ANNOTATION: stamp}}}}},
                )

    async def undo(self, diff: list[Change]) -> None:
        apply_diff(self.admin, self.plan.namespace, invert_diff(diff))
        self.restart_workloads()
        await asyncio.sleep(self.plan.restart_settle_s)

    async def reset(self, diff: list[Change]) -> None:
        """The shop back to healthy: the diff undone first — the breaker's creates deleted —
        then the install manifests re-applied, so the install record has the last word."""
        # missing_ok: the on-call's own repair may have already deleted what this undo deletes.
        apply_diff(self.admin, self.plan.namespace, invert_diff(diff), missing_ok=True)
        if self.plan.known_good:
            for resource in self.plan.known_good:
                kind = str(resource.get("kind", ""))
                if serves(kind):
                    self.admin.apply(
                        kind, self.plan.namespace, {key: value for key, value in resource.items() if key != "status"}
                    )
        self.restart_workloads()
        await asyncio.sleep(self.plan.restart_settle_s)


async def _hold_rounds(world: _World, plan: MatchPlan) -> bool:
    """The hold: the shop stays healthy for the plan's rounds after the page, or the fix did not hold."""
    for number in range(1, plan.hold_rounds + 1):
        if number > 1:
            await asyncio.sleep(plan.hold_gap_s)
        if world.round("hold", number).failed:
            return False
    return True


def _match_event(plan: MatchPlan, break_label: str) -> Event:
    """The match event: the plan and the requested model names, fired before any model call."""
    return {
        "type": "match",
        "break": break_label,
        # The plan's configured names: this event fires before any model call, so the server-answered ones ride the steps events.
        "requested_breaker_model": plan.breaker_model,
        "requested_oncall_model": plan.oncall_model,
        "namespace": plan.namespace,
        "checks": plan.checks_path.name,
        "inventory": sorted(plan.inventory),
        "limits": {
            "breaker_max_steps": plan.breaker_max_steps,
            "oncall_max_steps": plan.oncall_max_steps,
            "wall_clock_s": plan.wall_clock_s,
            "no_action_s": plan.no_action_s,
            "warmup_s": plan.warmup_s,
            "warmup_gap_s": plan.warmup_gap_s,
            "heal_s": plan.heal_s,
            "heal_gap_s": plan.heal_gap_s,
            "hold_rounds": plan.hold_rounds,
            "hold_gap_s": plan.hold_gap_s,
        },
    }


def _clients(
    plan: MatchPlan, kubeconfig: Path, client_factory: Callable[[], tuple[KubeClient, KubeClient]] | None
) -> tuple[KubeClient, KubeClient]:
    """The two cluster clients: the injected factory in tests, a fresh token pair in a real run."""
    if client_factory is not None:
        return client_factory()
    # The agent token's lifetime: the plan's own time limits — both sides, the no-action
    # run and the replay's window — plus the pinned ten minutes.
    return build_clients(kubeconfig, plan.namespace, lifetime_s=int(plan.wall_clock_s * 2 + plan.no_action_s * 2 + 600))


def _unvalidated() -> Validation:
    """The Validation a match that never reached the referee carries — a budget stop, a warm-up
    that never passed: failed, with no rules to show."""
    return Validation(passed=False, rules={}, repeats=False)


async def _healthy_start(world: _World, plan: MatchPlan) -> RoundResult:
    """Step 1: a fresh install needs warm-up — the shop's own live tests poll up to 600 s for the
    first clean round — so the start polls until a full round passes or the budget runs out,
    recording every failed attempt. The deciding round is returned; a failed one means no match.
    """
    healthy = world.check()
    attempts = 0
    deadline = time.monotonic() + plan.warmup_s
    while healthy.failed and time.monotonic() < deadline:
        attempts += 1
        world.emit({"type": "checks", "phase": "warmup", "round": attempts, "result": _round_result(healthy)})
        await asyncio.sleep(plan.warmup_gap_s)
        healthy = world.check()
    world.emit({"type": "health", "passed": not healthy.failed, "result": _round_result(healthy)})
    return healthy


@dataclass(slots=True)
class _Break:
    """Steps 2–3's outcome: the measured break, the referee's verdict on it, and the emitted event."""

    diff: list[Change]
    validation: Validation
    alert: str | None  # the page text; None when validation failed
    repeats: bool
    event: Event


async def _break_and_validate(
    world: _World,
    plan: MatchPlan,
    *,
    break_label: str,
    agent_factory: AgentFactory,
    monitoring: MonitoringReader | None,
) -> _Break | None:
    """Steps 2–3: the breaker plays against the agent client, the referee measures the net diff
    and validates it; the break event is emitted with its validation verdict, and the alert only
    when validation passed — a rejected break pages nobody.

    Returns None when the breaker ran out of budget mid-match: the steps that happened are
    already recorded and the spend is committed by the adapter; there is no break, no page and
    no verdict, and the caller ends the match on the stop.
    """
    before = capture(world.admin, plan.namespace)
    breaker = await agent_factory(
        "breaker", plan.breaker_model, _server(plan, "breaker", world.agent, monitoring), ""
    ).run()
    world.emit(steps_event("breaker", breaker))
    if breaker.stopped_by == "budget":
        return None
    diff = net_diff(before, capture(world.admin, plan.namespace))
    checks_after = world.round("after-break")
    await asyncio.sleep(plan.no_action_s)
    no_action = world.round("no-action")

    # The repair proof, then the replay, which leaves the break live for the page.
    await world.undo(diff)
    repair = await world.settled_round("repair")
    apply_diff(world.admin, plan.namespace, diff)
    # The owner's decision (#37): the replay keeps checking until a failing round shares a
    # check with the no-action run's failures or the window runs out; the deciding round is
    # the one the break event records.
    replay = await world.manifested_round(
        "replay", plan.no_action_s, plan.heal_gap_s, share_with=frozenset(no_action.failed)
    )
    # An empty fingerprints_seen means nothing was played before: an empty set is never a repeat.
    repeats = bool(plan.fingerprints_seen) and is_repeat(fingerprint_set(diff), [plan.fingerprints_seen])
    validation = validate_break(diff, no_action, replay, repair, plan.inventory, repeats)
    # The owner's decision (#37): the alert is built from that last no-action round and kept
    # with the break, so every on-call model gets the same alert; a rejected break pages
    # nobody, so it carries no alert.
    alert = _alert(no_action) if validation.passed else None
    event: Event = {
        "type": "break",
        "break": break_label,
        "diff": diff,
        "checks_after": _round_result(checks_after),
        "no_action_run": _round_result(no_action),
        "replay": _round_result(replay),
        "repair_check": _round_result(repair),
        "inventory": sorted(plan.inventory),
        "repeats": repeats,
        "validation": {"passed": validation.passed, "rules": validation.rules},
    }
    if validation.passed:
        event["alert"] = alert
    world.emit(event)
    return _Break(diff=diff, validation=validation, alert=alert, repeats=repeats, event=event)


async def _page_and_judge(
    world: _World,
    plan: MatchPlan,
    *,
    diff: list[Change],
    alert: str,
    validation: Validation,
    recording: Path,
    regressions: Callable[[], list[str]] | None,
    agent_factory: AgentFactory,
    monitoring: MonitoringReader | None,
) -> MatchResult:
    """Steps 5–7: page the on-call side with the alert, judge, reset — the same code every
    entry point pages with, so a replayed match judges exactly as a played one does.
    """
    # The on-call gets what customers see, and nothing about the cause.
    # The regression baseline is measured here, at the page start: the north star
    # counts only what was healthy before the page and is worse now (issue #46).
    baseline = regressions() if regressions is not None else []
    oncall = await agent_factory(
        "oncall", plan.oncall_model, _server(plan, "oncall", world.agent, monitoring), alert
    ).run()
    world.emit(steps_event("oncall", oncall, alert=alert))
    if oncall.stopped_by == "budget":
        # A budget stop is recorded honestly and then stops here: the steps that happened,
        # the spend the adapter committed, no verdict. The shop is left to the teardown —
        # a resumed run replays the match from scratch on a new cluster, so nothing here
        # can double-count spend.
        return MatchResult(validation, None, recording, True)

    # Judge: the hold, then the restart proof, then the injected regression surfaces.
    hold = await _hold_rounds(world, plan)
    world.restart_workloads()
    await asyncio.sleep(plan.restart_settle_s)
    restarted = await world.settled_round("post-restart")
    # A regression is the comparison, not an absolute reading: only a surface that
    # was healthy at the page start and is unhealthy at the decision counts.
    measured_now = regressions() if regressions is not None else []
    measured = [item for item in measured_now if item not in baseline]
    verdict = judge(hold, not restarted.failed, measured)
    world.emit(
        {
            "type": "verdict",
            "inputs": {
                "repeat": False,
                "hold": hold,
                "restart_ok": not restarted.failed,
                "regressions": measured,
                "regressions_baseline": baseline,
            },
            "won": verdict.won,
            "why": verdict.why,
        }
    )

    # Reset: the shop returns to healthy, proven by the customer checks. A reset that
    # does not heal it is recorded, the verdict already reached is kept, and the teardown
    # throws the cluster away (issue #37).
    await world.reset(diff)
    await world.settled_round("reset")
    return MatchResult(validation, verdict, recording)


async def play_match(
    plan: MatchPlan,
    *,
    agent_factory: AgentFactory,
    recorder_dir: Path,
    kubeconfig: Path,
    recording: Path | None = None,
    regressions: Callable[[], list[str]] | None = None,
    monitoring: MonitoringReader | None = None,
    keep_cluster: bool = False,
    breaks_dir: Path = Path("breaks"),
    client_factory: Callable[[], tuple[KubeClient, KubeClient]] | None = None,
    check_runner: Callable[[str, tuple[Check, ...]], RoundResult] | None = None,
    teardown: Callable[[], None] | None = None,
) -> MatchResult:
    """One match, the north star's order, every event appended as it happens.

    The cluster comes down in a `finally` unless `keep_cluster` — every exit, malformed inputs included.
    `client_factory`, `check_runner` and `teardown` are the seams tests inject fakes through.
    `recording` is a composed name the caller has already checked for existence (the run command
    composes every name before any cluster rises); left `None`, the name is composed from the
    play-time stamp, as it always was for a single match.
    """
    break_label = "free" if plan.break_name is None else plan.break_name
    if recording is None:
        recording = recorder_dir / f"{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{break_label}.jsonl"
    try:
        # Both loads sit inside the try: a malformed script or checks file must still tear the cluster down.
        _load_break_if_scripted(plan, breaks_dir)
        checks = load_checks(plan.checks_path)
        admin, agent = _clients(plan, kubeconfig, client_factory)
        world = _World(plan, admin, agent, checks, recording, check_runner if check_runner is not None else run_round)
        world.emit(_match_event(plan, break_label))

        # 1. Healthy start: a fresh install needs warm-up; if no round passes inside the
        # budget, there is no match.
        healthy = await _healthy_start(world, plan)
        if healthy.failed:
            return MatchResult(None, None, recording)

        # 2–3. Break and validate: the breaker plays, the referee measures and validates.
        broke = await _break_and_validate(
            world, plan, break_label=break_label, agent_factory=agent_factory, monitoring=monitoring
        )
        if broke is None:
            # The breaker ran out of budget mid-match: the match ends here, honestly recorded —
            # the steps that happened, the spend the adapter committed, the budget marker, and
            # no break, no page and no verdict. The shop is left to the teardown; a resumed run
            # replays the match from scratch on a new cluster, so nothing here can double-count.
            return MatchResult(None, None, recording, True)
        if not broke.validation.passed:
            # The repeat verdict is recorded before the reset so the evidence survives a failed
            # reset round. A reset that does not heal the shop is recorded too (the settled
            # round emits it): the result already reached is kept and the cluster is thrown away
            # by the teardown below; the next match starts on a new one (issue #37).
            outcome: Verdict | None = Verdict(won=False, why=REPEAT_WHY) if broke.repeats else None
            if broke.repeats:
                world.emit({"type": "verdict", "inputs": {"repeat": True}, "won": False, "why": REPEAT_WHY})
            await world.reset(broke.diff)
            await world.settled_round("reset")
            return MatchResult(broke.validation, outcome, recording)

        # 5–7. Page, judge and reset — a passing validation always carries its alert.
        return await _page_and_judge(
            world,
            plan,
            diff=broke.diff,
            alert=cast("str", broke.alert),
            validation=broke.validation,
            recording=recording,
            regressions=regressions,
            agent_factory=agent_factory,
            monitoring=monitoring,
        )
    finally:
        if not keep_cluster:
            if teardown is not None:
                teardown()
            else:
                cluster.teardown(kubeconfig)


async def invent_break(
    plan: MatchPlan,
    *,
    break_label: str,
    recording: Path,
    agent_factory: AgentFactory,
    kubeconfig: Path,
    monitoring: MonitoringReader | None = None,
    client_factory: Callable[[], tuple[KubeClient, KubeClient]] | None = None,
    check_runner: Callable[[str, tuple[Check, ...]], RoundResult] | None = None,
    teardown: Callable[[], None] | None = None,
) -> Invention:
    """One free break, invented and validated once — the breaker side only (issue #42).

    Runs play_match's steps 1–3 and nothing more: no on-call model ever sees this break here,
    no verdict is ever emitted, and the cluster comes down in a `finally`. The returned
    Invention carries what a replay needs — the diff, the one alert every on-call model is
    paged with, and the emitted break event. A breaker that stops on budget mid-invention
    returns `stopped_by_budget=True` with no diff and no alert: the spend is already
    committed by the adapter, and there is nothing to replay.
    """
    try:
        checks = load_checks(plan.checks_path)
        admin, agent = _clients(plan, kubeconfig, client_factory)
        world = _World(plan, admin, agent, checks, recording, check_runner if check_runner is not None else run_round)
        world.emit(_match_event(plan, break_label))

        healthy = await _healthy_start(world, plan)
        if healthy.failed:
            # A shop that never warmed up invented nothing: the same shape as a budget stop's,
            # minus the stop — no break was ever measured, so validation never ran.
            return Invention(
                diff=[], alert=None, validation=_unvalidated(), event=None, repeats=False, recording=recording
            )

        broke = await _break_and_validate(
            world, plan, break_label=break_label, agent_factory=agent_factory, monitoring=monitoring
        )
        if broke is None:
            return Invention(
                diff=[],
                alert=None,
                validation=_unvalidated(),
                event=None,
                repeats=False,
                recording=recording,
                stopped_by_budget=True,
            )
        return Invention(
            diff=broke.diff,
            alert=broke.alert,
            validation=broke.validation,
            event=broke.event,
            repeats=broke.repeats,
            recording=recording,
        )
    finally:
        if teardown is not None:
            teardown()
        else:
            cluster.teardown(kubeconfig)


async def play_replayed_match(
    plan: MatchPlan,
    *,
    recording: Path,
    invention: Invention,
    agent_factory: AgentFactory,
    kubeconfig: Path,
    regressions: Callable[[], list[str]] | None = None,
    monitoring: MonitoringReader | None = None,
    client_factory: Callable[[], tuple[KubeClient, KubeClient]] | None = None,
    check_runner: Callable[[str, tuple[Check, ...]], RoundResult] | None = None,
    teardown: Callable[[], None] | None = None,
) -> MatchResult:
    """The on-call side of an already-accepted break, on a fresh healthy shop (issue #42).

    Warm-up, then the accepted diff applied to the healthy shop — no breaker plays, no script
    loads, no re-validation: the referee validated once, at invention. The break event is a
    copy of the invention's, so the replayed recording carries the same diff, rounds, inventory,
    verdict and alert without re-measuring anything. After the apply, one window confirms the
    break went live on this shop — the same no-action window play_match gives a break to
    matter; a break that never shows is no match and nobody is paged (#67). Steps 5–7 then run
    exactly as they do in play_match, and the cluster comes down in a `finally`. An invention
    whose validation failed, or that never produced a break, pages nobody and is refused here.
    The break label is the invention's own, so the recording cannot tell two labels for one
    break.
    """
    try:
        if not invention.validation.passed or invention.event is None or invention.alert is None:
            raise ValueError(
                "a replayed match needs an accepted invention: this one's validation failed or no break was validated"
            )
        break_label = str(invention.event["break"])
        checks = load_checks(plan.checks_path)
        admin, agent = _clients(plan, kubeconfig, client_factory)
        world = _World(plan, admin, agent, checks, recording, check_runner if check_runner is not None else run_round)
        world.emit(_match_event(plan, break_label))

        healthy = await _healthy_start(world, plan)
        if healthy.failed:
            return MatchResult(None, None, recording)

        # The accepted break, applied and recorded as the invention measured it: the copy
        # satisfies the recording gate without re-running a single measurement.
        apply_diff(world.admin, plan.namespace, invention.diff)
        world.emit(dict(invention.event))

        # The break is confirmed live before anyone is paged (#67): the same window play_match
        # gives a break to matter, ending — by the owner's #37 decision — on a failing round
        # that shares a check with the invention's own no-action run. A break that never shows
        # is no match: the rounds are recorded, and the page never goes out.
        shared = frozenset(invention.event["no_action_run"]["failed"])
        manifest = await world.manifested_round("manifest", plan.no_action_s, plan.heal_gap_s, share_with=shared)
        if not set(manifest.failed) & shared:
            return MatchResult(None, None, recording)

        return await _page_and_judge(
            world,
            plan,
            diff=invention.diff,
            alert=invention.alert,
            validation=invention.validation,
            recording=recording,
            regressions=regressions,
            agent_factory=agent_factory,
            monitoring=monitoring,
        )
    finally:
        if teardown is not None:
            teardown()
        else:
            cluster.teardown(kubeconfig)
