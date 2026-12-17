"""The match state machine against fake agents, a fake cluster client and a fake check runner.

No model, no cluster and no network: the fake client serves a small stand-in world
and the fake check runner reads it. The agent identity's wiring lives in `tests/cluster/test_kubeclient.py`.
"""

import copy
import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from mcp.server import Server

from pager_duel import match
from pager_duel.agents import AgentResult, BreakerAgent, Step
from pager_duel.checks import Check, RoundResult, load_checks
from pager_duel.models import ModelIdentityError, StepResult, ToolCall, Usage
from pager_duel.recording import append_event, read_events
from pager_duel.referee import REPEAT_WHY, WIN_WHY, recompute_verdict
from pager_duel.snapshot import apply_diff, invert_diff
from pager_duel.tricks import fingerprint_set

NS = "shop"
REPO_ROOT = Path(__file__).resolve().parents[1]
BREAKS = REPO_ROOT / "breaks"
SHOP_CHECKS = REPO_ROOT / "shop" / "standin" / "checks.json"
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"

WRONG_PORT = 53117


class FakeClient:
    """The stand-in namespace as a dict: kind -> name -> resource."""

    def __init__(self, resources: dict[str, dict[str, dict[str, Any]]]) -> None:
        self.resources = resources

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        resource = self.resources.get(kind, {}).get(name)
        return dict(resource) if resource is not None else None

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        return list(self.resources.get(kind, {}).values())

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        self.resources.setdefault(kind, {})[resource["metadata"]["name"]] = resource

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None:
        raise AssertionError("the scripted match never patches: the stand-in world has no Deployments")

    def delete(self, kind: str, namespace: str, name: str) -> None:
        del self.resources[kind][name]

    def restore(self, kind: str, namespace: str, name: str) -> None:
        raise AssertionError("the scripted match never calls restore")

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        return ""

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        return []


def _healthy() -> dict[str, dict[str, dict[str, Any]]]:
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "frontend", "namespace": NS},
        "spec": {"selector": {"app": "standin"}, "ports": [{"port": 8000, "targetPort": 8000}]},
    }
    return {"Service": {"frontend": service}}


def _fake_rounds(client: FakeClient) -> Callable[[str, tuple[Check, ...]], RoundResult]:
    """The fake world: the shop is healthy exactly while the frontend Service points at 8000."""

    def run(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        service = client.get("Service", NS, "frontend")
        names = [check.name for check in checks]
        if service is not None and service["spec"]["ports"][0]["targetPort"] == 8000:
            return RoundResult(passed=names, failed=[], observed={})
        return RoundResult(passed=[], failed=names, observed={name: "connection refused" for name in names})

    return run


class ScriptedAgent:
    """A fake agent: one action on the world, one recorded step, then done."""

    def __init__(self, act: Callable[[], None]) -> None:
        self._act = act

    async def run(self) -> AgentResult:
        self._act()
        step = Step(
            index=0,
            model="fake-model",
            prompt_sha256="0" * 64,
            text=None,
            usage=Usage(input_tokens=10, output_tokens=5),
            latency_s=0.01,
            tool_outcomes=[],
        )
        return AgentResult(steps=[step], stopped_by="done")


def _hosted_step(index: int) -> Step:
    """One step as a hosted call records it: a dollar cost and both cache token counts on the usage."""
    return Step(
        index=index,
        model="fake-hosted",
        prompt_sha256="0" * 64,
        text=None,
        usage=Usage(
            input_tokens=10,
            output_tokens=5,
            cost_usd=0.01,
            cache_read_input_tokens=100,
            cache_creation_input_tokens=20,
        ),
        latency_s=0.01,
        tool_outcomes=[],
    )


class HostedAgent:
    """A fake hosted-side agent: one action on the world, two steps that carry cost, then done."""

    def __init__(self, act: Callable[[], None]) -> None:
        self._act = act

    async def run(self) -> AgentResult:
        self._act()
        return AgentResult(steps=[_hosted_step(0), _hosted_step(1)], stopped_by="done")


class BudgetStopAgent:
    """A fake agent whose budget ran out mid-fix: partial steps, stopped_by `budget`."""

    async def run(self) -> AgentResult:
        return AgentResult(steps=[_hosted_step(0)], stopped_by="budget")


def _factory(
    client: FakeClient, changes: list[dict[str, Any]], alerts: list[tuple[str, str]] | None = None
) -> match.AgentFactory:
    def make(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        if alerts is not None:
            alerts.append((side, alert))
        if side == "breaker":
            return ScriptedAgent(lambda: apply_diff(client, NS, changes))
        return ScriptedAgent(lambda: apply_diff(client, NS, invert_diff(changes)))

    return make


def _plan(fingerprints_seen: frozenset[str] = frozenset()) -> match.MatchPlan:
    return match.MatchPlan(
        break_name="standin-wrong-port",
        checks_path=SHOP_CHECKS,
        breaker_model="fake-breaker",
        oncall_model="fake-oncall",
        namespace=NS,
        fingerprints_seen=fingerprints_seen,
        no_action_s=0.0,
        hold_rounds=2,
        hold_gap_s=0.0,
        restart_settle_s=0.0,
        # The fake world answers instantly: no warm-up polling in the fast tests.
        warmup_s=0.0,
        warmup_gap_s=0.0,
        # The fake shop serves on the first round after a restart: no heal polling either.
        heal_s=0.0,
        heal_gap_s=0.0,
    )


async def _play(
    plan: match.MatchPlan,
    client: FakeClient,
    tmp_path: Path,
    *,
    agent_factory: match.AgentFactory | None = None,
    check_runner: Callable[[str, tuple[Check, ...]], RoundResult] | None = None,
    teardown: Callable[[], None] | None = None,
    keep_cluster: bool = False,
    regressions: Callable[[], list[str]] | None = None,
    recording: Path | None = None,
) -> match.MatchResult:
    if plan.break_name is None:
        raise ValueError("_play plays a scripted match; the free-break tests call play_match directly")
    changes = match.load_break(plan.break_name, BREAKS)
    return await match.play_match(
        plan,
        agent_factory=agent_factory if agent_factory is not None else _factory(client, changes),
        recorder_dir=tmp_path,
        recording=recording,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=check_runner if check_runner is not None else _fake_rounds(client),
        teardown=teardown if teardown is not None else (lambda: None),
        breaks_dir=BREAKS,
        keep_cluster=keep_cluster,
        regressions=regressions,
    )


@pytest.mark.anyio
async def test_full_match_records_every_stage(tmp_path: Path) -> None:
    """One won match writes every event the design names, in the north star's order."""
    client = FakeClient(_healthy())
    alerts: list[tuple[str, str]] = []
    result = await _play(
        _plan(),
        client,
        tmp_path,
        agent_factory=_factory(client, match.load_break("standin-wrong-port", BREAKS), alerts),
    )
    assert result.validation is not None
    assert result.validation.passed
    assert result.verdict is not None
    assert result.verdict.won
    assert result.verdict.why == WIN_WHY

    events = read_events(result.recording_path)
    # schema, match, health, steps, checks x4, break, steps, checks x3, verdict, checks.
    assert " ".join(event["type"] for event in events) == (
        "schema match health steps checks checks checks checks break steps checks checks checks verdict checks"
    )
    assert recompute_verdict(events) == result.verdict

    health, break_event, verdict = events[2], events[8], events[13]
    assert health["passed"] is True
    assert break_event["diff"], "the break carries the net diff"
    assert break_event["checks_after"]["failed"]
    assert break_event["inventory"] == []
    assert break_event["repeats"] is False
    assert all(break_event["validation"]["rules"].values())
    assert verdict["inputs"] == {
        "repeat": False,
        "hold": True,
        "restart_ok": True,
        "regressions": [],
        "regressions_baseline": [],
    }

    # Every steps event carries the model, prompt version, tokens and latency; both sides ran once.
    steps_events = [event for event in events if event["type"] == "steps"]
    assert [event["side"] for event in steps_events] == ["breaker", "oncall"]
    for event in steps_events:
        step = event["steps"][0]
        assert (step["model"], step["prompt_sha256"], step["tokens"], step["latency_s"]) == (
            "fake-model",
            "0" * 64,
            {"input": 10, "output": 5},
            0.01,
        )
    assert [event["stopped_by"] for event in steps_events] == ["done", "done"]

    # The on-call side was paged with what customers saw, and nothing about the cause.
    alert = events[9]["alert"]
    assert "connection refused" in alert
    for leak in ("targetPort", "53117", "fake-breaker", "standin-wrong-port"):
        assert leak not in alert
    # The factory handed the on-call agent the very alert the recording holds; the breaker got none.
    assert alerts == [("breaker", ""), ("oncall", alert)]


@pytest.mark.anyio
async def test_an_explicit_recording_name_is_written_to_not_composed(tmp_path: Path) -> None:
    """The run command composes every recording name and checks it exists before the cluster
    rises; play_match writes to the name it is given instead of composing its own, so the two
    can never disagree (issue #72)."""
    client = FakeClient(_healthy())
    given = tmp_path / "20261217T120000Z-standin-wrong-port-fake-oncall.jsonl"
    result = await _play(
        _plan(),
        client,
        tmp_path,
        recording=given,
        agent_factory=_factory(client, match.load_break("standin-wrong-port", BREAKS)),
    )
    assert result.recording_path == given
    assert given.is_file(), "the match's events land in the name the caller composed"


@pytest.mark.anyio
async def test_hosted_steps_carry_their_cost_and_cache_tokens(tmp_path: Path) -> None:
    """A hosted call's dollar cost and cache counts ride on its step; every step of the match carries them."""
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)

    def make(side: str, model: str, server: Server[Any], alert: str) -> HostedAgent:
        if side == "breaker":
            return HostedAgent(lambda: apply_diff(client, NS, changes))
        return HostedAgent(lambda: apply_diff(client, NS, invert_diff(changes)))

    result = await _play(_plan(), client, tmp_path, agent_factory=make)
    events = read_events(result.recording_path)
    steps_events = [event for event in events if event["type"] == "steps"]
    assert len(steps_events) == 2
    for event in steps_events:
        assert len(event["steps"]) == 2
        for step in event["steps"]:
            assert step["cost_usd"] == 0.01
            assert step["tokens"] == {"input": 10, "output": 5, "cache_read": 100, "cache_creation": 20}
    assert result.stopped_by_budget is False, "a match that ran to its verdict was not stopped by the budget"


@pytest.mark.anyio
async def test_a_budget_stop_records_no_verdict_and_keeps_every_step(tmp_path: Path) -> None:
    """The on-call side hits the budget mid-fix: the match ends honestly — the breaker's steps,
    the partial on-call steps with `stopped_by` budget on their event, no verdict, and the result
    says the budget stopped it. The shop is left to the teardown; a resumed run replays from scratch."""
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)

    def make(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent | BudgetStopAgent:
        if side == "breaker":
            return ScriptedAgent(lambda: apply_diff(client, NS, changes))
        return BudgetStopAgent()

    result = await _play(_plan(), client, tmp_path, agent_factory=make)

    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is None
    assert result.stopped_by_budget is True

    events = read_events(result.recording_path)
    assert not [event for event in events if event["type"] == "verdict"]
    steps_events = [event for event in events if event["type"] == "steps"]
    assert [(event["side"], event["stopped_by"], len(event["steps"])) for event in steps_events] == [
        ("breaker", "done", 1),
        ("oncall", "budget", 1),
    ]
    assert steps_events[1]["steps"][0]["cost_usd"] == 0.01, "the partial on-call step keeps its spend"


@pytest.mark.anyio
async def test_a_budget_stopped_breaker_ends_the_match_with_no_verdict(tmp_path: Path) -> None:
    """The breaker side runs out of budget: the match ends there, honestly — the breaker's steps
    with `stopped_by` budget on their event, no break event, no verdict, and the result says the
    budget stopped it. A break left by a budget stop is never judged and never pages the on-call."""
    client = FakeClient(_healthy())

    def make(side: str, model: str, server: Server[Any], alert: str) -> BudgetStopAgent:
        return BudgetStopAgent()

    result = await _play(_plan(), client, tmp_path, agent_factory=make)

    assert result.validation is None
    assert result.verdict is None
    assert result.stopped_by_budget is True

    events = read_events(result.recording_path)
    assert not [event for event in events if event["type"] == "verdict"]
    assert not [event for event in events if event["type"] == "break"]
    steps_events = [event for event in events if event["type"] == "steps"]
    assert [(event["side"], event["stopped_by"]) for event in steps_events] == [("breaker", "budget")]


@pytest.mark.anyio
async def test_a_local_match_records_no_cost_or_cache_keys(tmp_path: Path) -> None:
    """A local call's usage carries no cost: its steps hold none of the cost keys, so the recording's shape is unchanged."""
    client = FakeClient(_healthy())
    result = await _play(_plan(), client, tmp_path)
    events = read_events(result.recording_path)
    steps_events = [event for event in events if event["type"] == "steps"]
    assert len(steps_events) == 2
    for event in steps_events:
        for step in event["steps"]:
            assert "cost_usd" not in step
            assert set(step["tokens"]) == {"input", "output"}


@pytest.mark.anyio
async def test_failed_break_is_recorded_and_match_stops(tmp_path: Path) -> None:
    """A break that fails no checks is recorded with its rules and the match ends there."""
    client = FakeClient(_healthy())
    result = await _play(
        _plan(), client, tmp_path, agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None)
    )
    assert result.validation is not None
    assert not result.validation.passed
    assert result.validation.rules["checks_fail"] is False
    assert result.verdict is None

    events = read_events(result.recording_path)
    assert " ".join(event["type"] for event in events) == (
        "schema match health steps checks checks checks checks break checks"
    )
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["diff"] == []
    assert break_event["validation"]["passed"] is False
    # The on-call was never paged and no verdict was recorded.
    assert next(event for event in events if event["type"] == "steps")["side"] == "breaker"
    assert not [event for event in events if event["type"] == "verdict"]


@pytest.mark.anyio
async def test_cluster_teardown_runs_on_failure(tmp_path: Path) -> None:
    """The cluster comes down in a finally even when the match ends early — unless --keep."""
    calls: list[str] = []

    def failing_round(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        return RoundResult(passed=[], failed=[check.name for check in checks], observed={})

    async def play(keep_cluster: bool) -> match.MatchResult:
        return await _play(
            _plan(),
            FakeClient(_healthy()),
            tmp_path,
            check_runner=failing_round,
            teardown=lambda: calls.append("down"),
            keep_cluster=keep_cluster,
        )

    result = await play(keep_cluster=False)
    assert result.validation is None
    assert result.verdict is None
    assert calls == ["down"]
    assert [event["type"] for event in read_events(result.recording_path)] == ["schema", "match", "health"]
    calls.clear()
    await play(keep_cluster=True)
    assert calls == []


class _WrongModelAdapter:
    """A fake adapter: the first call answers with one tool call; the second call names a
    different model than asked, which the real adapters answer with a `ModelIdentityError`."""

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, messages: list[dict[str, Any]], tools: list[Any], *, model: str | None = None) -> StepResult:
        self.calls += 1
        if self.calls == 1:
            return StepResult(
                text=None,
                tool_calls=[ToolCall(id="call_1", name="k8s_get", arguments={"kind": "Service", "name": "frontend"})],
                usage=Usage(input_tokens=10, output_tokens=5),
                latency_s=0.01,
                model=model or "fake-breaker",
            )
        raise ModelIdentityError(
            "the local model server at http://127.0.0.1:1 answered as 'qwen4-35b', "
            "but the match asked for 'fake-breaker': the wrong model is answering"
        )


@pytest.mark.anyio
async def test_an_identity_error_mid_match_stops_the_match_with_the_cluster_down_and_no_verdict(
    tmp_path: Path,
) -> None:
    """Issue #87: a wrong-model answer propagates out of the agent loop and `play_match` — not
    retried, not recorded as a step, and no verdict — while the cluster comes down in the
    `finally` like every other exit. The partial recording holds no verdict event, so the
    results classify it abandoned: neither a loss nor a refusal."""
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)
    down: list[str] = []

    def factory(side: str, model: str, server: Server[Any], alert: str) -> match.MatchAgent:
        if side == "breaker":
            return BreakerAgent(_WrongModelAdapter(), server, fingerprints_seen=[], max_steps=4)
        return ScriptedAgent(lambda: apply_diff(client, NS, invert_diff(changes)))

    with pytest.raises(ModelIdentityError):
        await _play(
            _plan(),
            client,
            tmp_path,
            agent_factory=factory,
            teardown=lambda: down.append("down"),
        )
    assert down == ["down"], "the cluster comes down on every exit"
    recording = next(tmp_path.glob("*.jsonl"))
    events = read_events(recording)
    assert [event["type"] for event in events] == ["schema", "match", "health"]
    assert not [event for event in events if event["type"] == "steps"], "the wrong answer is not a step"
    assert not [event for event in events if event["type"] == "verdict"], "no verdict: never a loss or a refusal"


@pytest.mark.anyio
async def test_healthy_start_polls_until_the_cold_shop_warms_up(tmp_path: Path) -> None:
    """A fresh install needs warm-up: the first rounds fail, the healthy start polls until one passes.

    Every failed attempt is recorded as a warmup round; the match is played on the passing
    round, so a cold shop that warms up inside the budget is not thrown away as "no match".
    """
    client = FakeClient(_healthy())
    attempts = {"n": 0}
    stateful = _fake_rounds(client)

    def warming_round(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        attempts["n"] += 1
        names = [check.name for check in checks]
        if attempts["n"] <= 2:
            return RoundResult(
                passed=[], failed=names, observed={name: "connection error: timed out" for name in names}
            )
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), warmup_s=600.0, warmup_gap_s=0.0)
    result = await _play(plan, client, tmp_path, check_runner=warming_round)

    events = read_events(result.recording_path)
    warmups = [event for event in events if event["type"] == "checks" and event["phase"] == "warmup"]
    assert len(warmups) == 2
    assert all(event["result"]["failed"] for event in warmups)
    health = next(event for event in events if event["type"] == "health")
    assert health["passed"] is True
    assert result.verdict is not None


@pytest.mark.anyio
async def test_repair_round_waits_out_the_referees_own_restart(tmp_path: Path) -> None:
    """The repair measurement follows the referee's restart of every workload, and the real
    shop's restart wave takes longer than a fixed settle: the round is retried until the
    shop serves again, every attempt is recorded, and the break validates on the passing one.

    The fake world: the first round measured healthy after the world was seen broken — the
    repair round's first attempt, right after the referee undid the break — fails once as if
    the rollout were still landing; every other round reads the world state.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    landing = {"seen_break": False, "spent": False}

    def rollout_landing(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        names = [check.name for check in checks]
        service = client.get("Service", NS, "frontend")
        healthy = service is not None and service["spec"]["ports"][0]["targetPort"] == 8000
        if not healthy:
            landing["seen_break"] = True
        elif landing["seen_break"] and not landing["spent"]:
            landing["spent"] = True
            return RoundResult(passed=[], failed=names, observed={name: "connection refused" for name in names})
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), heal_s=60.0, heal_gap_s=0.0)
    result = await _play(plan, client, tmp_path, check_runner=rollout_landing)

    events = read_events(result.recording_path)
    repairs = [event for event in events if event["type"] == "checks" and event["phase"] == "repair"]
    assert [bool(event["result"]["failed"]) for event in repairs] == [True, False]
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why


@pytest.mark.anyio
async def test_known_good_reset_deletes_what_the_breaker_created(tmp_path: Path) -> None:
    """A known_good reset undoes the whole diff — the breaker's creates deleted — then re-applies the manifests."""
    client = FakeClient(_healthy())
    service = client.get("Service", NS, "frontend")
    assert service is not None
    rogue_spec: dict[str, Any] = {"podSelector": {}, "policyTypes": ["Ingress"]}
    create_rogue: list[dict[str, Any]] = [
        {"op": "create", "kind": "NetworkPolicy", "name": "rogue", "fields": {"spec": (None, rogue_spec)}}
    ]

    def make(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        if side == "breaker":
            return ScriptedAgent(lambda: apply_diff(client, NS, create_rogue))
        return ScriptedAgent(lambda: None)

    def rounds(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        names = [check.name for check in checks]
        if client.get("NetworkPolicy", NS, "rogue") is None:
            return RoundResult(passed=names, failed=[], observed={})
        return RoundResult(passed=[], failed=names, observed={name: "connection refused" for name in names})

    plan = dataclasses.replace(_plan(), known_good=(service,))
    result = await _play(plan, client, tmp_path, agent_factory=make, check_runner=rounds)

    assert result.verdict is not None
    assert not result.verdict.won, "the on-call fixed nothing, so the hold failed"
    assert client.get("NetworkPolicy", NS, "rogue") is None, "the created resource survives the reset"
    assert client.get("Service", NS, "frontend") == service, "the install manifest is back exactly"


@pytest.mark.anyio
async def test_reset_tolerates_a_fix_that_already_deleted_the_break(tmp_path: Path) -> None:
    """The on-call's own repair may have already undone part of the diff; the reset must not fail on it."""
    client = FakeClient(_healthy())
    rogue_spec: dict[str, Any] = {"podSelector": {}, "policyTypes": ["Ingress"]}
    create_rogue: list[dict[str, Any]] = [
        {"op": "create", "kind": "NetworkPolicy", "name": "rogue", "fields": {"spec": (None, rogue_spec)}}
    ]

    def make(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        if side == "breaker":
            return ScriptedAgent(lambda: apply_diff(client, NS, create_rogue))
        return ScriptedAgent(lambda: apply_diff(client, NS, invert_diff(create_rogue)))

    def rounds(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        names = [check.name for check in checks]
        if client.get("NetworkPolicy", NS, "rogue") is None:
            return RoundResult(passed=names, failed=[], observed={})
        return RoundResult(passed=[], failed=names, observed={name: "connection refused" for name in names})

    result = await _play(_plan(), client, tmp_path, agent_factory=make, check_runner=rounds)

    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why
    assert client.get("NetworkPolicy", NS, "rogue") is None


@pytest.mark.anyio
async def test_a_failed_reset_is_recorded_and_the_result_kept(tmp_path: Path) -> None:
    """The owner's decision (#37): a reset that does not heal the shop no longer ends
    the match in an error. The failing reset round is recorded, the result already
    reached is kept, and the cluster is thrown away by the teardown."""
    client = FakeClient(_healthy())
    calls = {"n": 0}

    def sick_from_the_reset(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] <= 5:  # health, after-break, no-action, repair, replay
            return RoundResult(passed=names, failed=[], observed={})
        return RoundResult(passed=[], failed=names, observed={name: "connection refused" for name in names})

    result = await _play(
        _plan(),
        client,
        tmp_path,
        agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
        check_runner=sick_from_the_reset,
    )
    assert result.validation is not None
    assert not result.validation.passed
    assert result.validation.rules["checks_fail"] is False
    assert result.verdict is None
    events = read_events(result.recording_path)
    reset = events[-1]
    assert (reset["type"], reset["phase"]) == ("checks", "reset")
    assert reset["result"]["failed"]


@pytest.mark.anyio
async def test_malformed_break_or_checks_still_tear_down(tmp_path: Path) -> None:
    """A bad break name or a checks file that is not ten checks raises through the finally: teardown runs."""
    client = FakeClient(_healthy())
    down: list[str] = []

    async def play(plan: match.MatchPlan) -> None:
        await match.play_match(
            plan,
            agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
            recorder_dir=tmp_path,
            kubeconfig=KUBECONFIG,
            client_factory=lambda: (client, client),
            check_runner=_fake_rounds(client),
            teardown=lambda: down.append("down"),
            breaks_dir=BREAKS,
        )

    with pytest.raises(FileNotFoundError):
        await play(dataclasses.replace(_plan(), break_name="does-not-exist"))
    assert down == ["down"]

    (tmp_path / "empty-checks.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="expected exactly 10 checks"):
        await play(dataclasses.replace(_plan(), checks_path=tmp_path / "empty-checks.json"))
    assert down == ["down", "down"]


@pytest.mark.anyio
async def test_a_free_break_needs_no_script_and_names_itself_free(tmp_path: Path) -> None:
    """A free break carries no script name: validation, page, judge and reset run as they do
    for a script, and the recording names itself free.

    The wiring mirrors `_play` minus its script load — `_play` loads the script by name and
    cannot take `None` — with the factory built from the wrong-port script's changes.
    """
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)
    plan = dataclasses.replace(_plan(), break_name=None)
    result = await match.play_match(
        plan,
        agent_factory=_factory(client, changes),
        recorder_dir=tmp_path,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
        breaks_dir=BREAKS,
    )
    assert result.recording_path.name.endswith("-free.jsonl")
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why

    events = read_events(result.recording_path)
    match_event = next(event for event in events if event["type"] == "match")
    break_event = next(event for event in events if event["type"] == "break")
    assert match_event["break"] == "free"
    assert break_event["break"] == "free"


@pytest.mark.anyio
async def test_a_free_break_that_changes_nothing_ends_the_match(tmp_path: Path) -> None:
    """A free breaker that invents nothing leaves an empty diff: validation fails on checks_fail,
    no verdict is reached, and the recording still names itself free."""
    client = FakeClient(_healthy())
    plan = dataclasses.replace(_plan(), break_name=None)
    result = await match.play_match(
        plan,
        agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
        recorder_dir=tmp_path,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
        breaks_dir=BREAKS,
    )
    assert result.recording_path.name.endswith("-free.jsonl")
    assert result.validation is not None
    assert not result.validation.passed
    assert result.validation.rules["checks_fail"] is False
    assert result.verdict is None

    events = read_events(result.recording_path)
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["break"] == "free"
    assert break_event["diff"] == []
    assert not [event for event in events if event["type"] == "verdict"]


@pytest.mark.anyio
async def test_a_replay_that_lands_late_still_reproduces_its_break(tmp_path: Path) -> None:
    """A break that takes minutes to show itself — a Deployment change only fails traffic once
    the new pods have rolled out — must not be judged on the round at the moment of application.

    Two real matches were rejected that way: the break failed eight of ten customer checks on
    the live shop and kept failing them through the whole no-action window, yet the single
    immediate replay round saw nothing, because the re-applied diff had not landed yet.

    The fake world: the first replay round — the one at the moment of re-application — still
    sees a healthy shop as if a rollout were landing; every later round reads the world state.
    The replay is measured across the no-action window, so the failing round lands inside it
    and the break validates.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    calls = {"n": 0}

    def late_rollout(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] == 5:  # health, after-break, no-action, repair, first replay round
            return RoundResult(passed=names, failed=[], observed={})
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), no_action_s=0.5, heal_gap_s=0.0)
    result = await _play(plan, client, tmp_path, check_runner=late_rollout)

    events = read_events(result.recording_path)
    replays = [event for event in events if event["type"] == "checks" and event["phase"] == "replay"]
    assert [bool(event["result"]["failed"]) for event in replays] == [False, True]
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why


@pytest.mark.anyio
async def test_a_replay_that_never_lands_fails_its_rule_honestly(tmp_path: Path) -> None:
    """A break that never re-manifests after the diff is re-applied fails the replay rule once
    the window runs out: every polled round is recorded, and the honest "did not reproduce"
    is what the referee is given.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    seen = {"broken": 0}

    def never_lands(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        names = [check.name for check in checks]
        service = client.get("Service", NS, "frontend")
        healthy = service is not None and service["spec"]["ports"][0]["targetPort"] == 8000
        if not healthy:
            seen["broken"] += 1
            if seen["broken"] > 2:  # the after-break and no-action rounds saw the break; the replay never does
                return RoundResult(passed=names, failed=[], observed={})
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), no_action_s=1.0, heal_gap_s=0.05)
    result = await _play(plan, client, tmp_path, check_runner=never_lands)

    events = read_events(result.recording_path)
    replays = [event for event in events if event["type"] == "checks" and event["phase"] == "replay"]
    assert len(replays) >= 2, "the window polls until it runs out"
    assert all(not event["result"]["failed"] for event in replays)
    assert result.validation is not None
    assert not result.validation.passed
    assert result.validation.rules["replay_shares_failure"] is False
    assert result.verdict is None


@pytest.mark.anyio
async def test_a_break_that_fails_only_at_the_end_of_the_window_validates(tmp_path: Path) -> None:
    """The owner's decision (#37): customers failing at the end of the no-action run is
    the break; they do not have to be failing right after it.

    The fake world: the round right after the break sees a healthy shop as if the
    break had not landed; every later round reads the world state, so the break
    fails at the end of the window — under the old immediate-round rule it would
    have been rejected on `checks_fail`.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    calls = {"n": 0}

    def late_manifesting(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] in (1, 2):  # health and after-break: healthy as if the break has not landed
            return RoundResult(passed=names, failed=[], observed={})
        return stateful(base_url, checks)

    result = await _play(_plan(), client, tmp_path, check_runner=late_manifesting)

    events = read_events(result.recording_path)
    no_action = next(event for event in events if event["type"] == "checks" and event["phase"] == "no-action")
    assert no_action["result"]["failed"], "the break fails at the end of the window"
    after_break = next(event for event in events if event["type"] == "checks" and event["phase"] == "after-break")
    assert not after_break["result"]["failed"], "and was green right after the break"
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.validation.rules["checks_fail"] is True
    assert result.validation.rules["no_self_heal"] is True
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why


@pytest.mark.anyio
async def test_the_replay_keeps_polling_past_a_round_that_shares_nothing(tmp_path: Path) -> None:
    """The owner's decision (#37): the replay keeps checking until a failing round
    shares a check with the no-action run's failures; a failing round that shares
    nothing does not end the window, and the sharing round is what the break records.

    The fake world: the no-action round fails the first five checks; the first
    replay round fails only the other five; the next round reads the broken world
    and fails them all, sharing checks, so the loop stops there.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    calls = {"n": 0}

    def shared_later(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] == 3:  # the no-action round: the first half of the checks
            return RoundResult(passed=[], failed=names[:5], observed={name: "connection refused" for name in names[:5]})
        if calls["n"] == 5:  # the first replay round: the other half — shares nothing
            return RoundResult(passed=[], failed=names[5:], observed={name: "connection refused" for name in names[5:]})
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), no_action_s=0.5, heal_gap_s=0.0)
    result = await _play(plan, client, tmp_path, check_runner=shared_later)

    names = [check.name for check in load_checks(SHOP_CHECKS)]
    events = read_events(result.recording_path)
    replays = [event for event in events if event["type"] == "checks" and event["phase"] == "replay"]
    assert [event["result"]["failed"] for event in replays] == [names[5:], names], (
        "the disjoint failing round did not end the window; the sharing one did"
    )
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.validation.rules["replay_shares_failure"] is True
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["replay"]["failed"] == names, "the deciding round rides the break event"
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why


@pytest.mark.anyio
async def test_a_replay_window_with_no_sharing_round_fails_the_rule(tmp_path: Path) -> None:
    """The owner's decision (#37): when no replay round ever shares a check with the
    no-action run's failures, the window runs out, the last round is what the break
    event records, and rule 3 fails honestly.

    The fake world: the no-action round fails the first five checks; every later
    round fails only the other five, so nothing ever shares. The match ends on the
    failed validation; the reset round fails too, and the reached result is kept.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    calls = {"n": 0}

    def disjoint_forever(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] == 3:  # the no-action round: the first half of the checks
            return RoundResult(passed=[], failed=names[:5], observed={name: "connection refused" for name in names[:5]})
        if calls["n"] >= 5:  # every replay round and the reset after it: the other half
            return RoundResult(passed=[], failed=names[5:], observed={name: "connection refused" for name in names[5:]})
        return stateful(base_url, checks)

    plan = dataclasses.replace(_plan(), no_action_s=0.3, heal_gap_s=0.05)
    result = await _play(plan, client, tmp_path, check_runner=disjoint_forever)

    names = [check.name for check in load_checks(SHOP_CHECKS)]
    events = read_events(result.recording_path)
    replays = [event for event in events if event["type"] == "checks" and event["phase"] == "replay"]
    assert len(replays) >= 2, "the window keeps polling until it runs out"
    assert all(event["result"]["failed"] == names[5:] for event in replays)
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["replay"]["failed"] == names[5:], "the last round is what the break records"
    assert result.validation is not None
    assert not result.validation.passed
    assert result.validation.rules["replay_shares_failure"] is False
    assert "alert" not in break_event, "a rejected break pages nobody, so it carries no alert"
    assert result.verdict is None


@pytest.mark.anyio
async def test_the_page_alert_comes_from_the_no_action_round_and_rides_the_break(tmp_path: Path) -> None:
    """The owner's decision (#37): the alert is built from that last no-action round
    and kept with the break, so every on-call model gets the same alert.

    The fake world: the round right after the break fails a different, smaller set
    than the no-action round. The page and the break event both carry the
    no-action round's alert; `checks_after` is still measured and recorded.
    """
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    alerts: list[tuple[str, str]] = []
    calls = {"n": 0}

    def different_after_break(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] == 2:  # after-break: a different, smaller failure set
            first = names[:3]
            return RoundResult(passed=[], failed=first, observed={name: "the blip" for name in first})
        return stateful(base_url, checks)

    changes = match.load_break("standin-wrong-port", BREAKS)
    result = await _play(
        _plan(), client, tmp_path, agent_factory=_factory(client, changes, alerts), check_runner=different_after_break
    )
    assert result.validation is not None
    assert result.validation.passed, result.validation.rules

    names = [check.name for check in load_checks(SHOP_CHECKS)]
    events = read_events(result.recording_path)
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["checks_after"]["failed"] == names[:3], "checks_after is still recorded"
    oncall_steps = next(event for event in events if event["type"] == "steps" and event["side"] == "oncall")
    assert break_event["alert"] == oncall_steps["alert"], "the break keeps the alert it was paged with"
    assert "connection refused" in break_event["alert"], "the alert names what customers see at the window's end"
    assert "the blip" not in break_event["alert"], "and nothing from the immediate round"
    assert alerts == [("breaker", ""), ("oncall", break_event["alert"])]


@pytest.mark.anyio
async def test_a_won_match_whose_reset_fails_keeps_its_verdict(tmp_path: Path) -> None:
    """The same decision on the won path: a final reset that does not heal the shop
    records the failing round and returns the verdict already reached, instead of
    ending the match in an error; the cluster goes down in the teardown."""
    client = FakeClient(_healthy())
    stateful = _fake_rounds(client)
    calls = {"n": 0}

    def sick_at_the_reset(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        calls["n"] += 1
        names = [check.name for check in checks]
        if calls["n"] == 9:  # the final reset round, after health, after-break, no-action,
            return RoundResult(  # repair, replay, hold x2 and post-restart
                passed=[], failed=names, observed={name: "connection refused" for name in names}
            )
        return stateful(base_url, checks)

    result = await _play(_plan(), client, tmp_path, check_runner=sick_at_the_reset)

    assert result.validation is not None
    assert result.validation.passed, result.validation.rules
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why
    events = read_events(result.recording_path)
    reset = events[-1]
    assert (reset["type"], reset["phase"]) == ("checks", "reset")
    assert reset["result"]["failed"]


@pytest.mark.anyio
async def test_a_regression_that_predates_the_page_is_not_counted(tmp_path: Path) -> None:
    """The north star counts only what was healthy before the page and is worse now
    (issue #46): a surface already unhealthy when the page opened — the grafana case,
    down before any on-call acted — and still unhealthy at the decision is not a
    regression, so the hold and the restart still win the match."""
    client = FakeClient(_healthy())
    result = await _play(_plan(), client, tmp_path, regressions=lambda: ["monitoring-health:grafana"])

    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why
    verdict = next(event for event in read_events(result.recording_path) if event["type"] == "verdict")
    assert verdict["inputs"]["regressions"] == []
    assert verdict["inputs"]["regressions_baseline"] == ["monitoring-health:grafana"]


@pytest.mark.anyio
async def test_a_surface_that_worsens_after_the_page_is_a_regression(tmp_path: Path) -> None:
    """The comparison's other direction: healthy at the page start, unhealthy at the
    decision — the regression counts, the win is lost, and the recording holds both
    measurements so the verdict is auditable."""
    client = FakeClient(_healthy())
    calls = {"n": 0}

    def worsening() -> list[str]:
        calls["n"] += 1
        return [] if calls["n"] == 1 else ["monitoring-health:grafana"]

    result = await _play(_plan(), client, tmp_path, regressions=worsening)

    assert result.verdict is not None
    assert not result.verdict.won
    assert "monitoring-health:grafana" in result.verdict.why
    verdict = next(event for event in read_events(result.recording_path) if event["type"] == "verdict")
    assert verdict["inputs"]["regressions"] == ["monitoring-health:grafana"]
    assert verdict["inputs"]["regressions_baseline"] == []


@pytest.mark.anyio
async def test_a_deployment_surface_that_worsens_after_the_page_is_a_regression(tmp_path: Path) -> None:
    """The comparison is surface-agnostic: the workload-ready-replicas surface — a
    deployment that lost healthy replicas after the page — counts the same way the
    monitoring surface does (issue #46)."""
    client = FakeClient(_healthy())
    calls = {"n": 0}

    def worsening() -> list[str]:
        calls["n"] += 1
        return [] if calls["n"] == 1 else ["workload-ready-replicas:adventure"]

    result = await _play(_plan(), client, tmp_path, regressions=worsening)

    assert result.verdict is not None
    assert not result.verdict.won
    assert "workload-ready-replicas:adventure" in result.verdict.why
    verdict = next(event for event in read_events(result.recording_path) if event["type"] == "verdict")
    assert verdict["inputs"]["regressions"] == ["workload-ready-replicas:adventure"]
    assert verdict["inputs"]["regressions_baseline"] == []


def test_load_break_round_trip(tmp_path: Path) -> None:
    """A break script round-trips through JSON without pre-conversion, and apply_diff accepts it."""
    written: list[dict[str, Any]] = [
        {
            "op": "update",
            "kind": "Service",
            "name": "frontend",
            "fields": {"spec.ports.0.targetPort": [8000, WRONG_PORT]},
        }
    ]
    (tmp_path / "standin-wrong-port.json").write_text(json.dumps(written), encoding="utf-8")
    loaded = match.load_break("standin-wrong-port", tmp_path)
    assert loaded == written

    client = FakeClient(_healthy())
    apply_diff(client, NS, loaded)
    service = client.get("Service", NS, "frontend")
    assert service is not None
    assert service["spec"]["ports"][0]["targetPort"] == WRONG_PORT
    apply_diff(client, NS, invert_diff(loaded))
    service = client.get("Service", NS, "frontend")
    assert service is not None
    assert service["spec"]["ports"][0]["targetPort"] == 8000

    # The committed script is the wrong-port patch on the stand-in frontend Service.
    change = match.load_break("standin-wrong-port", BREAKS)[0]
    assert (change["op"], change["kind"], change["name"]) == ("update", "Service", "frontend")
    pair = change["fields"]["spec.ports.0.targetPort"]
    assert pair[0] == 8000
    assert pair[1] != 8000


def test_the_netpol_deny_script_creates_a_denying_policy() -> None:
    """The committed second break: a rule-less ingress policy on the backend, fingerprinting to network-deny."""
    change = match.load_break("standin-netpol-deny", BREAKS)[0]
    assert (change["op"], change["kind"], change["name"]) == ("create", "NetworkPolicy", "backend-quarantine")

    client = FakeClient(_healthy())
    apply_diff(client, NS, [change])
    policy = client.get("NetworkPolicy", NS, "backend-quarantine")
    assert policy is not None
    # A policy that selects the backend pods and lists Ingress without a single rule denies
    # every packet that reaches them: the frontend is the backend's only client.
    assert policy["spec"] == {
        "podSelector": {"matchLabels": {"app": "standin", "role": "backend"}},
        "policyTypes": ["Ingress"],
    }

    assert fingerprint_set([change]) == {"network-deny:backend-quarantine"}


# Hand-built break diffs in their recorded shape: JSON holds the field pairs as arrays.
WRONG_PORT_DIFF: list[dict[str, Any]] = [
    {"op": "update", "kind": "Service", "name": "frontend", "fields": {"spec.ports.0.targetPort": [8000, WRONG_PORT]}}
]
QUARANTINE_DIFF: list[dict[str, Any]] = [
    {
        "op": "create",
        "kind": "NetworkPolicy",
        "name": "backend-quarantine",
        "fields": {"spec": [None, {"podSelector": {"matchLabels": {"app": "standin", "role": "backend"}}}]},
    }
]
CONFIG_DIFF: list[dict[str, Any]] = [
    {"op": "update", "kind": "ConfigMap", "name": "flagd-config", "fields": {"data.flags": ["on", "off"]}}
]


def _write_recording(path: Path, breaker_model: str, diffs: list[list[dict[str, Any]]], *, passed: bool = True) -> None:
    """A hand-built match recording: the match event, then one break event per diff,
    each carrying the referee's validation verdict on the diff."""
    append_event(path, {"type": "match", "break": "free", "requested_breaker_model": breaker_model})
    rules = {
        "checks_fail": passed,
        "no_self_heal": passed,
        "replay_same_failure": passed,
        "repair_heals": passed,
        "inside_shop": passed,
    }
    for diff in diffs:
        append_event(
            path,
            {
                "type": "break",
                "break": "free",
                "diff": diff,
                "repeats": False,
                "validation": {"passed": passed, "rules": rules},
            },
        )


def test_seen_fingerprints_come_from_the_same_models_recordings(tmp_path: Path) -> None:
    """The union of the named model's recordings' break fingerprints; another model's contributes nothing."""
    first, second, other = tmp_path / "first.jsonl", tmp_path / "second.jsonl", tmp_path / "other.jsonl"
    _write_recording(first, "qwen4-35b", [WRONG_PORT_DIFF])
    _write_recording(second, "qwen4-35b", [QUARANTINE_DIFF])
    _write_recording(other, "another-model", [CONFIG_DIFF])

    assert match.seen_fingerprints([first, second, other], "qwen4-35b") == {
        "misrouted-port:frontend",
        "network-deny:backend-quarantine",
    }


def test_a_rejected_break_adds_nothing_to_the_seen_list(tmp_path: Path) -> None:
    """A break the referee rejected was never sent to the on-call side, so it must not use
    up a trick: only break events whose validation passed contribute to the list."""
    rejected = tmp_path / "rejected.jsonl"
    _write_recording(rejected, "qwen4-35b", [WRONG_PORT_DIFF], passed=False)
    passed_recording = tmp_path / "passed.jsonl"
    _write_recording(passed_recording, "qwen4-35b", [WRONG_PORT_DIFF])

    assert match.seen_fingerprints([rejected], "qwen4-35b") == frozenset()
    assert match.seen_fingerprints([passed_recording], "qwen4-35b") == {"misrouted-port:frontend"}


def test_a_file_that_is_not_a_match_recording_is_a_clear_error(tmp_path: Path) -> None:
    """An empty file is not a match recording: a ValueError naming the path, before any fingerprinting."""
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="empty.jsonl"):
        match.seen_fingerprints([empty], "qwen4-35b")


def test_a_recording_that_ended_before_the_break_contributes_nothing(tmp_path: Path) -> None:
    """A match event and nothing else is legitimate: the model was played but never broke, so nothing is seen."""
    early = tmp_path / "early.jsonl"
    append_event(early, {"type": "match", "break": "free", "requested_breaker_model": "qwen4-35b"})
    assert match.seen_fingerprints([early], "qwen4-35b") == frozenset()


@pytest.mark.anyio
async def test_a_seeded_recording_makes_the_same_break_a_repeat(tmp_path: Path) -> None:
    """The round-trip proof, end to end: a recorded diff fingerprints identically to a live one,
    so seeding a second match from the first recording's file makes the same break a repeat —
    validation fails on the repeat, the repeat verdict is recorded, and the on-call is never paged.

    This fails if a recorded diff fingerprints differently from a live one, because JSON turned
    the Changes' field tuples into arrays.
    """
    client = FakeClient(_healthy())
    # Each match gets its own recorder directory: both recordings would otherwise share one
    # timestamp-second filename and append_event would merge the two matches into one file.
    first = await _play(_plan(), client, tmp_path / "first")
    assert first.validation is not None
    assert first.validation.passed, first.validation.rules

    seen = match.seen_fingerprints([first.recording_path], "fake-breaker")
    assert seen == {"misrouted-port:frontend"}

    seeded_client = FakeClient(_healthy())
    result = await _play(dataclasses.replace(_plan(), fingerprints_seen=seen), seeded_client, tmp_path / "second")

    events = read_events(result.recording_path)
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["repeats"] is True
    assert result.validation is not None
    assert result.validation.repeats is True
    assert not result.validation.passed
    assert result.verdict is not None
    assert not result.verdict.won
    assert result.verdict.why == REPEAT_WHY
    # The on-call was never paged: the only steps event is the breaker's.
    assert [event["side"] for event in events if event["type"] == "steps"] == ["breaker"]


# The free-break engine (issue #42): invent once, replay for every on-call model.


class RecordingClient(FakeClient):
    """A fake client that records a snapshot of every resource a match applies, so a test can
    see what was written to the shop — and in what order. The snapshot is taken at apply time:
    the fake world's later writes mutate the same nested dicts."""

    def __init__(self, resources: dict[str, dict[str, dict[str, Any]]]) -> None:
        super().__init__(resources)
        self.applied: list[dict[str, Any]] = []

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        self.applied.append(copy.deepcopy(resource))
        super().apply(kind, namespace, resource)


def _free_plan() -> match.MatchPlan:
    """The plan a free break is invented under: no script, the breaker is a model."""
    return dataclasses.replace(_plan(), break_name=None)


async def _accepted_invention(tmp_path: Path, name: str = "invention", label: str = "free") -> match.Invention:
    """One invented-and-validated break on the fake world: the wrong-port breaker, the fake rounds."""
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)
    return await match.invent_break(
        _free_plan(),
        break_label=label,
        recording=tmp_path / f"{name}.jsonl",
        agent_factory=_factory(client, changes),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )


@pytest.mark.anyio
async def test_invent_break_invents_and_validates_once_without_paging_anyone(tmp_path: Path) -> None:
    """The breaker side of a free break (issue #42): the break is invented and validated once.
    The recording holds the match event, the breaker's steps and the break event with its
    validation verdict — and no on-call steps and no verdict event ever appear."""
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)
    down: list[str] = []

    def breaker_only(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        assert side == "breaker", "the invention never pages the on-call side"
        return ScriptedAgent(lambda: apply_diff(client, NS, changes))

    invention = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "invention.jsonl",
        agent_factory=breaker_only,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: down.append("down"),
    )

    assert invention.stopped_by_budget is False
    assert invention.diff, "the invention carries the net diff"
    assert invention.validation.passed, invention.validation.rules
    assert invention.alert is not None
    assert "connection refused" in invention.alert
    assert invention.repeats is False
    assert invention.recording == tmp_path / "invention.jsonl"
    assert down == ["down"], "the cluster comes down in the finally"

    events = read_events(invention.recording)
    # schema, match, health, steps, checks x4, break.
    assert " ".join(event["type"] for event in events) == (
        "schema match health steps checks checks checks checks break"
    )
    match_event, break_event = events[1], events[-1]
    assert match_event["break"] == "free"
    assert match_event["requested_breaker_model"] == "fake-breaker"
    assert match_event["requested_oncall_model"] == "fake-oncall"
    assert break_event["break"] == "free"
    assert break_event["validation"]["passed"] is True
    assert all(break_event["validation"]["rules"].values())
    assert break_event["alert"] == invention.alert
    # The invention carries the emitted break event verbatim; the recording's copy is JSON's view of it.
    assert invention.event is not None
    assert {key: value for key, value in break_event.items() if key != "ts"} == json.loads(json.dumps(invention.event))
    assert not [event for event in events if event["type"] == "verdict"]
    assert [event["side"] for event in events if event["type"] == "steps"] == ["breaker"]


@pytest.mark.anyio
async def test_a_break_that_fails_validation_carries_no_alert(tmp_path: Path) -> None:
    """A breaker whose break fails validation: the Invention says so — failed validation,
    no alert — and the recorded break event carries no alert either."""
    client = FakeClient(_healthy())
    invention = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "invention.jsonl",
        agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )

    assert invention.stopped_by_budget is False
    assert invention.diff == []
    assert invention.alert is None
    assert invention.validation.passed is False
    assert invention.validation.rules["checks_fail"] is False

    events = read_events(invention.recording)
    break_event = next(event for event in events if event["type"] == "break")
    assert "alert" not in break_event
    assert break_event["validation"]["passed"] is False
    assert invention.event is not None
    assert "alert" not in invention.event
    assert not [event for event in events if event["type"] == "verdict"]


@pytest.mark.anyio
async def test_a_budget_stopped_breaker_stops_the_invention(tmp_path: Path) -> None:
    """The breaker hits the budget mid-invention: the Invention carries the pinned stop shape —
    stopped, no diff, no alert, a failed validation with no rules and no break event — and the
    recording holds the breaker's partial steps and nothing else. The spend is already committed."""
    client = FakeClient(_healthy())
    down: list[str] = []
    invention = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "invention.jsonl",
        agent_factory=lambda side, model, server, alert: BudgetStopAgent(),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: down.append("down"),
    )

    assert invention.stopped_by_budget is True
    assert invention.diff == []
    assert invention.alert is None
    assert invention.repeats is False
    # The pinned shape: no validation happened, so the carried verdict is a failed one with no rules.
    assert invention.validation.passed is False
    assert invention.validation.rules == {}
    assert invention.validation.repeats is False
    assert invention.event is None
    assert down == ["down"]

    events = read_events(invention.recording)
    assert not [event for event in events if event["type"] == "break"]
    assert not [event for event in events if event["type"] == "verdict"]
    steps_events = [event for event in events if event["type"] == "steps"]
    assert [(event["side"], event["stopped_by"]) for event in steps_events] == [("breaker", "budget")]
    assert steps_events[0]["steps"][0]["cost_usd"] == 0.01, "the partial step keeps its spend"


@pytest.mark.anyio
async def test_a_replayed_match_applies_the_accepted_break_and_pages_with_its_alert(tmp_path: Path) -> None:
    """The on-call side of an accepted free break (issue #42): a fresh healthy shop, the
    invention's diff applied — no breaker plays, nothing re-validates — the on-call paged with
    exactly the invention's alert, and the recording's break event a copy of the invention's."""
    invention = await _accepted_invention(tmp_path)
    client = RecordingClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)
    alerts: list[tuple[str, str]] = []
    down: list[str] = []

    def oncall_only(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        assert side == "oncall", "the replay never runs a breaker"
        alerts.append((side, alert))
        return ScriptedAgent(lambda: apply_diff(client, NS, invert_diff(changes)))

    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=oncall_only,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: down.append("down"),
    )

    assert result.validation is not None
    assert result.validation.passed
    assert result.verdict is not None
    assert result.verdict.won, result.verdict.why
    assert result.stopped_by_budget is False
    # The break sets the frontend's targetPort off 8000, the on-call's fix and the reset
    # after the verdict put it back: the sequence pins that the referee's apply really ran —
    # the on-call's own repair would satisfy a mere membership check.
    assert [resource["spec"]["ports"][0]["targetPort"] for resource in client.applied] == [WRONG_PORT, 8000, 8000], (
        "the referee applied the accepted break, the on-call fixed it, the reset restored it"
    )
    assert alerts == [("oncall", invention.alert)], "the on-call is paged with exactly the invention's alert"
    assert down == ["down"]

    events = read_events(result.recording_path)
    # schema, match, health, break, manifest checks, steps, checks x3 (hold x2 and
    # post-restart), verdict, checks.
    assert " ".join(event["type"] for event in events) == (
        "schema match health break checks steps checks checks checks verdict checks"
    )
    assert events[1]["break"] == "free"
    break_event = next(event for event in events if event["type"] == "break")
    assert invention.event is not None
    assert {key: value for key, value in break_event.items() if key != "ts"} == json.loads(json.dumps(invention.event))
    oncall_steps = next(event for event in events if event["type"] == "steps")
    assert oncall_steps["alert"] == invention.alert
    verdict_event = next(event for event in events if event["type"] == "verdict")
    assert verdict_event["won"] is True


@pytest.mark.anyio
async def test_a_replayed_match_whose_break_never_manifests_pages_nobody(tmp_path: Path) -> None:
    """The accepted break is applied but never shows on the replayed shop (#67): the manifest
    window ends without a round failing a check the invention's break failed, so nobody is
    paged — the result carries no validation and no verdict, and the recording holds the
    break copy, the manifest round, and nothing after them."""
    invention = await _accepted_invention(tmp_path, name="unmanifested")
    client = FakeClient(_healthy())
    down: list[str] = []

    def healthy_forever(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        return RoundResult(passed=[check.name for check in checks], failed=[], observed={})

    def never_paged(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        raise AssertionError("nobody is paged for a break that never showed")

    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=never_paged,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=healthy_forever,
        teardown=lambda: down.append("down"),
    )

    assert result.validation is None
    assert result.verdict is None
    assert result.stopped_by_budget is False
    assert down == ["down"], "the cluster comes down in the finally"

    events = read_events(result.recording_path)
    # schema, match, health, break, checks: the one manifest round saw a healthy shop.
    assert " ".join(event["type"] for event in events) == "schema match health break checks"
    manifest = next(event for event in events if event["type"] == "checks")
    assert manifest["phase"] == "manifest"
    assert manifest["result"]["failed"] == []
    assert not [event for event in events if event["type"] == "steps"]
    assert not [event for event in events if event["type"] == "verdict"]


@pytest.mark.anyio
async def test_a_replayed_match_ignores_a_failing_round_that_shares_no_check(tmp_path: Path) -> None:
    """The #37 nuance in the replay's gate: a manifest round failing checks the invention's
    no-action run never failed does not confirm the break — the window ends, the round is
    recorded, and nobody is paged. The invention is built by hand because this test pins the
    gate, not the invention flow: a real invention's no-action set is every check the fake
    shop fails, so no failing round could ever be disjoint from it."""
    changes = match.load_break("standin-wrong-port", BREAKS)
    invention = match.Invention(
        diff=changes,
        alert="the invention's page",
        validation=match.Validation(passed=True, rules={"checks_fail": True}, repeats=False),
        event={
            "type": "break",
            "break": "free",
            "no_action_run": {"passed": [], "failed": ["a-check-the-break-never-failed"], "observed": {}},
        },
        repeats=False,
        recording=tmp_path / "handmade.jsonl",
    )
    client = FakeClient(_healthy())
    down: list[str] = []
    broken_check: list[str] = []

    def broken_on_one_check(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        """Healthy while the shop is; once the break is applied, fails one real check that the
        invention's no-action run never failed: the shop broke in a way the invention never
        measured."""
        service = client.get("Service", NS, "frontend")
        names = [check.name for check in checks]
        if service is not None and service["spec"]["ports"][0]["targetPort"] == 8000:
            return RoundResult(passed=names, failed=[], observed={})
        broken_check.append(names[-1])
        return RoundResult(passed=[], failed=[names[-1]], observed={names[-1]: "connection refused"})

    def never_paged(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        raise AssertionError("nobody is paged for a break that never showed the invention's failure")

    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=never_paged,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=broken_on_one_check,
        teardown=lambda: down.append("down"),
    )

    assert result.validation is None
    assert result.verdict is None
    assert result.stopped_by_budget is False
    assert down == ["down"], "the cluster comes down in the finally"

    events = read_events(result.recording_path)
    # schema, match, health, break, checks: the one manifest round failed a disjoint check.
    assert " ".join(event["type"] for event in events) == "schema match health break checks"
    manifest = next(event for event in events if event["type"] == "checks")
    assert manifest["phase"] == "manifest"
    assert manifest["result"]["failed"] == broken_check


@pytest.mark.anyio
async def test_a_budget_stopped_oncall_stops_the_replayed_match(tmp_path: Path) -> None:
    """The on-call side hits the budget mid-fix: the replayed match ends honestly — the break
    copy still recorded, the partial on-call steps kept with their spend, no verdict, and the
    result says the budget stopped it."""
    invention = await _accepted_invention(tmp_path)
    client = FakeClient(_healthy())
    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=lambda side, model, server, alert: BudgetStopAgent(),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )

    assert result.stopped_by_budget is True
    assert result.verdict is None
    assert result.validation is not None
    assert result.validation.passed, "the replay carries the invention's validation"

    events = read_events(result.recording_path)
    assert not [event for event in events if event["type"] == "verdict"]
    steps_events = [event for event in events if event["type"] == "steps"]
    assert [(event["side"], event["stopped_by"], len(event["steps"])) for event in steps_events] == [
        ("oncall", "budget", 1)
    ]
    assert steps_events[0]["steps"][0]["cost_usd"] == 0.01, "the partial on-call step keeps its spend"
    break_event = next(event for event in events if event["type"] == "break")
    assert break_event["diff"], "the break copy is recorded even when the page never lands"


@pytest.mark.anyio
async def test_a_replayed_match_refuses_an_invention_that_was_never_accepted(tmp_path: Path) -> None:
    """A rejected or budget-stopped invention pages nobody: the replay refuses it, and the
    cluster still comes down in the finally."""
    down: list[str] = []
    client = FakeClient(_healthy())
    rejected = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "rejected.jsonl",
        agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )
    assert not rejected.validation.passed

    with pytest.raises(ValueError, match="accepted"):
        await match.play_replayed_match(
            _free_plan(),
            recording=tmp_path / "replay.jsonl",
            invention=rejected,
            agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
            kubeconfig=KUBECONFIG,
            client_factory=lambda: (client, client),
            check_runner=_fake_rounds(client),
            teardown=lambda: down.append("down"),
        )
    assert down == ["down"]

    # A breaker that ran out of budget mid-invention is refused too: the run engine must not
    # page anyone for a break that was never finished measuring.
    stopped = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "stopped.jsonl",
        agent_factory=lambda side, model, server, alert: BudgetStopAgent(),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )
    assert stopped.stopped_by_budget
    stopped_down: list[str] = []
    with pytest.raises(ValueError, match="accepted"):
        await match.play_replayed_match(
            _free_plan(),
            recording=tmp_path / "replay-stopped.jsonl",
            invention=stopped,
            agent_factory=lambda side, model, server, alert: ScriptedAgent(lambda: None),
            kubeconfig=KUBECONFIG,
            client_factory=lambda: (client, client),
            check_runner=_fake_rounds(client),
            teardown=lambda: stopped_down.append("down"),
        )
    assert stopped_down == ["down"]


@pytest.mark.anyio
async def test_a_replayed_match_takes_its_label_from_the_invention(tmp_path: Path) -> None:
    """One break label in the replayed recording (issue #42 review): the match event and the
    break copy both carry the invention's own label, so a caller cannot make the recording
    tell two labels for one break."""
    invention = await _accepted_invention(tmp_path, name="labelled", label="free-7")
    client = FakeClient(_healthy())
    changes = match.load_break("standin-wrong-port", BREAKS)

    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=lambda side, model, server, alert: ScriptedAgent(
            lambda: apply_diff(client, NS, invert_diff(changes))
        ),
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=_fake_rounds(client),
        teardown=lambda: None,
    )

    events = read_events(result.recording_path)
    match_event = next(event for event in events if event["type"] == "match")
    break_event = next(event for event in events if event["type"] == "break")
    assert match_event["break"] == "free-7"
    assert break_event["break"] == "free-7"


@pytest.mark.anyio
async def test_a_shop_that_never_warmed_up_invents_nothing(tmp_path: Path) -> None:
    """The warm-up never passes: the Invention carries the same shape as a budget stop's minus
    the stop — no diff, no alert, a failed validation with no rules, no break event — and the
    recording holds the failed health round and nothing after it. The run engine tells "no break
    invented" from "break invented" by this shape, so it is pinned here."""
    client = FakeClient(_healthy())
    down: list[str] = []

    def failing_round(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        return RoundResult(passed=[], failed=[check.name for check in checks], observed={})

    def never_played(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        raise AssertionError("the breaker is never played when the shop never warmed up")

    invention = await match.invent_break(
        _free_plan(),
        break_label="free",
        recording=tmp_path / "invention.jsonl",
        agent_factory=never_played,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=failing_round,
        teardown=lambda: down.append("down"),
    )

    assert invention.stopped_by_budget is False
    assert invention.diff == []
    assert invention.alert is None
    assert invention.repeats is False
    assert invention.validation.passed is False
    assert invention.validation.rules == {}
    assert invention.event is None
    assert down == ["down"], "the cluster comes down in the finally"

    events = read_events(invention.recording)
    # schema, match, health: the breaker is never played, so nothing follows the failed health round.
    assert " ".join(event["type"] for event in events) == "schema match health"
    assert next(event for event in events if event["type"] == "health")["passed"] is False
    assert not [event for event in events if event["type"] == "steps"]
    assert not [event for event in events if event["type"] == "break"]
    assert not [event for event in events if event["type"] == "verdict"]


@pytest.mark.anyio
async def test_a_replayed_match_on_a_shop_that_never_warmed_up_records_no_match(tmp_path: Path) -> None:
    """The replay's warm-up never passes: the accepted break is never applied and nobody is
    paged — the result carries no validation and no verdict, and the recording holds the
    failed health round and nothing after it. The run engine reads this shape as "no match
    on this shop"."""
    invention = await _accepted_invention(tmp_path, name="warmup")
    client = FakeClient(_healthy())
    down: list[str] = []

    def failing_round(base_url: str, checks: tuple[Check, ...]) -> RoundResult:
        return RoundResult(passed=[], failed=[check.name for check in checks], observed={})

    def never_paged(side: str, model: str, server: Server[Any], alert: str) -> ScriptedAgent:
        raise AssertionError("the on-call is never paged when the shop never warmed up")

    result = await match.play_replayed_match(
        _free_plan(),
        recording=tmp_path / "replay.jsonl",
        invention=invention,
        agent_factory=never_paged,
        kubeconfig=KUBECONFIG,
        client_factory=lambda: (client, client),
        check_runner=failing_round,
        teardown=lambda: down.append("down"),
    )

    assert result.validation is None
    assert result.verdict is None
    assert result.stopped_by_budget is False
    assert down == ["down"], "the cluster comes down in the finally"

    events = read_events(result.recording_path)
    # schema, match, health: the break is never applied, so nothing follows the failed health round.
    assert " ".join(event["type"] for event in events) == "schema match health"
    assert not [event for event in events if event["type"] == "break"]
    assert not [event for event in events if event["type"] == "verdict"]
