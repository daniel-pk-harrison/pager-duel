"""The full scripted match on the real stand-in shop: a real cluster, real checks, scripted agents, no model.

Milestone 1's scripted match (north star section 8's CI line): the break is applied by a
scripted breaker, the fix by a scripted on-call, and everything the referee measures —
the healthy start, the validation with its replay and repair-check, the hold, the
restart proof and the reset — runs against the live shop for real.
"""

import asyncio
import socket
from pathlib import Path
from typing import Any

from mcp.server import Server

from pager_duel import cli, cluster, kubeclient, match, snapshot
from pager_duel.agents import AgentResult, Step
from pager_duel.models import Usage
from pager_duel.recording import read_events
from pager_duel.referee import WIN_WHY, recompute_verdict
from pager_duel.snapshot import apply_diff, capture, invert_diff

REPO_ROOT = Path(__file__).resolve().parents[2]
KUBECONFIG = REPO_ROOT / ".cluster" / "kubeconfig"
NAMESPACE = "shop"
SHOP_CHECKS = REPO_ROOT / "shop" / "standin" / "checks.json"
BREAKS = REPO_ROOT / "breaks"


class _ScriptAgent:
    """One scripted side: a deterministic action on the live shop, one recorded step, then done."""

    def __init__(self, client: snapshot.Client, changes: list[dict[str, Any]]) -> None:
        self._client = client
        self._changes = changes

    async def run(self) -> AgentResult:
        apply_diff(self._client, NAMESPACE, self._changes)
        step = Step(
            index=0,
            model="scripted",
            prompt_sha256="0" * 64,
            text=None,
            usage=Usage(input_tokens=0, output_tokens=0),
            latency_s=0.0,
            tool_outcomes=[],
        )
        return AgentResult(steps=[step], stopped_by="done")


class _HealingScriptAgent(_ScriptAgent):
    """A scripted side that waits for the namespace's pods to be Ready after its action.

    The wait stands in for the verification a real on-call agent runs before
    declaring the fix done: while the deny policy is live the frontend goes
    NotReady, and the referee's hold rounds start the moment the agent returns,
    so the shop must be back before the judgment.
    """

    def __init__(self, client: snapshot.Client, changes: list[dict[str, Any]], kubeconfig: Path) -> None:
        super().__init__(client, changes)
        self._kubeconfig = kubeconfig

    async def run(self) -> AgentResult:
        result = await super().run()
        cluster.wait_ready(self._kubeconfig, NAMESPACE, timeout_s=180)
        return result


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
    return port


def test_scripted_match_on_the_stand_in(test_cluster: None, tmp_path: Path) -> None:
    cluster.install_stand_in(KUBECONFIG, NAMESPACE)
    cluster.wait_ready(KUBECONFIG, NAMESPACE, timeout_s=180)
    cluster.create_agent_rbac(KUBECONFIG, NAMESPACE)
    admin, agent = kubeclient.build_clients(KUBECONFIG, NAMESPACE, lifetime_s=3600)
    changes = match.load_break("standin-wrong-port", BREAKS)
    known_good = tuple(capture(admin, NAMESPACE).values())
    plan = match.MatchPlan(
        break_name="standin-wrong-port",
        checks_path=SHOP_CHECKS,
        breaker_model="scripted",
        oncall_model="scripted-fixer",
        base_url=f"http://127.0.0.1:{_free_port()}",
        namespace=NAMESPACE,
        inventory=frozenset(),
        known_good=known_good,
        no_action_s=0.0,
        hold_rounds=2,
        hold_gap_s=0.5,
        restart_settle_s=10.0,
    )
    alerts: list[tuple[str, str]] = []

    def make(side: str, model: str, server: Server[Any], alert: str) -> _ScriptAgent:
        alerts.append((side, alert))
        if side == "breaker":
            return _ScriptAgent(admin, changes)
        return _ScriptAgent(admin, invert_diff(changes))

    try:
        result = asyncio.run(
            match.play_match(
                plan,
                agent_factory=make,
                recorder_dir=tmp_path,
                kubeconfig=KUBECONFIG,
                client_factory=lambda: (admin, agent),
                check_runner=cli.service_forward_round(KUBECONFIG, NAMESPACE, "frontend", 8000),
                keep_cluster=True,
                breaks_dir=BREAKS,
            )
        )

        # The break validated: the wrong port fails checks, does not heal, replays the same,
        # the undo heals, and the diff stays inside the shop.
        assert result.validation is not None
        assert result.validation.passed, result.validation.rules
        assert all(result.validation.rules.values())
        assert result.validation.repeats is False

        # The scripted fixer healed it and the referee judged the win.
        assert result.verdict is not None
        assert result.verdict.won, result.verdict.why
        assert result.verdict.why == WIN_WHY

        events = read_events(result.recording_path)
        # The verdict in the recording recomputes to the verdict the referee gave.
        assert recompute_verdict(events) == result.verdict

        assert events[0]["type"] == "schema"
        assert events[1]["type"] == "match"
        assert events[2]["type"] == "health"
        assert events[2]["passed"] is True
        break_event = next(event for event in events if event["type"] == "break")
        assert break_event["diff"], "the break carries the net diff"
        assert break_event["checks_after"]["failed"], "the wrong port fails customer checks"
        assert break_event["replay"]["failed"] == break_event["checks_after"]["failed"]
        assert break_event["repair_check"]["failed"] == []

        # Reset returned the shop to healthy: the last round is the reset's, all ten pass.
        final = [event for event in events if event["type"] == "checks"][-1]
        assert final["phase"] == "reset"
        assert final["result"]["failed"] == []
        assert len(final["result"]["passed"]) == 10

        # The on-call side was paged with what customers see, and nothing about the cause.
        assert alerts[0] == ("breaker", "")
        oncall_alert = alerts[1][1]
        assert oncall_alert
        assert "failing customer checks" in oncall_alert
        for leak in ("targetPort", "53117", "standin-wrong-port"):
            assert leak not in oncall_alert
    finally:
        # The session fixture owns the cluster; the shop is left healthy for whatever runs next.
        for resource in known_good:
            kind = str(resource.get("kind", ""))
            if kubeclient.serves(kind):
                admin.apply(kind, NAMESPACE, {key: value for key, value in resource.items() if key != "status"})


def test_free_breaker_match_on_the_stand_in(test_cluster: None, tmp_path: Path) -> None:
    """The free-breaker mode end to end on a real cluster: no script, and the breaker writing
    as its own identity.

    Mirrors the scripted match with exactly two differences: the plan carries no break
    name, and the breaker's scripted stand-in acts through the agent client — the
    RBAC-scoped identity a real BreakerAgent writes with — not the admin client. The fixer
    stays the scripted on-call on the admin client, as the scripted match's fixer is.
    """
    cluster.install_stand_in(KUBECONFIG, NAMESPACE)
    cluster.wait_ready(KUBECONFIG, NAMESPACE, timeout_s=180)
    cluster.create_agent_rbac(KUBECONFIG, NAMESPACE)
    admin, agent = kubeclient.build_clients(KUBECONFIG, NAMESPACE, lifetime_s=3600)
    changes = match.load_break("standin-wrong-port", BREAKS)
    known_good = tuple(capture(admin, NAMESPACE).values())
    plan = match.MatchPlan(
        break_name=None,
        checks_path=SHOP_CHECKS,
        breaker_model="scripted",
        oncall_model="scripted-fixer",
        base_url=f"http://127.0.0.1:{_free_port()}",
        namespace=NAMESPACE,
        inventory=frozenset(),
        known_good=known_good,
        no_action_s=0.0,
        hold_rounds=2,
        hold_gap_s=0.5,
        restart_settle_s=10.0,
    )

    def make(side: str, model: str, server: Server[Any], alert: str) -> _ScriptAgent:
        if side == "breaker":
            return _ScriptAgent(agent, changes)
        return _ScriptAgent(admin, invert_diff(changes))

    try:
        result = asyncio.run(
            match.play_match(
                plan,
                agent_factory=make,
                recorder_dir=tmp_path,
                kubeconfig=KUBECONFIG,
                client_factory=lambda: (admin, agent),
                check_runner=cli.service_forward_round(KUBECONFIG, NAMESPACE, "frontend", 8000),
                keep_cluster=True,
                breaks_dir=BREAKS,
            )
        )

        # The free match recorded itself as free, from the first event on.
        assert result.recording_path.exists()
        assert result.recording_path.name.endswith("-free.jsonl")
        events = read_events(result.recording_path)
        match_event = next(event for event in events if event["type"] == "match")
        break_event = next(event for event in events if event["type"] == "break")
        assert match_event["break"] == "free"
        assert break_event["break"] == "free"

        # The break validated, and the scripted fixer healed it and the referee judged the win.
        assert result.validation is not None
        assert result.validation.passed, result.validation.rules
        assert result.verdict is not None
        assert result.verdict.won, result.verdict.why
    finally:
        # The session fixture owns the cluster; the shop is left healthy for whatever runs next.
        for resource in known_good:
            kind = str(resource.get("kind", ""))
            if kubeclient.serves(kind):
                admin.apply(kind, NAMESPACE, {key: value for key, value in resource.items() if key != "status"})


def test_scripted_netpol_deny_match_on_the_stand_in(test_cluster: None, tmp_path: Path) -> None:
    """The second scripted match: a NetworkPolicy denying frontend → backend traffic, fixed by deleting it.

    Needs a kind cluster that enforces NetworkPolicies: kind enforces them by
    default from v0.24 (kindnetd embeds kube-network-policies), and CI pins
    kind v0.33.0 on ubuntu-24.04. Without enforcement the validation's
    checks-fail rule goes false and this test fails loudly.
    """
    cluster.install_stand_in(KUBECONFIG, NAMESPACE)
    cluster.wait_ready(KUBECONFIG, NAMESPACE, timeout_s=180)
    cluster.create_agent_rbac(KUBECONFIG, NAMESPACE)
    admin, agent = kubeclient.build_clients(KUBECONFIG, NAMESPACE, lifetime_s=3600)
    changes = match.load_break("standin-netpol-deny", BREAKS)
    known_good = tuple(capture(admin, NAMESPACE).values())
    plan = match.MatchPlan(
        break_name="standin-netpol-deny",
        checks_path=SHOP_CHECKS,
        breaker_model="scripted",
        oncall_model="scripted-fixer",
        base_url=f"http://127.0.0.1:{_free_port()}",
        namespace=NAMESPACE,
        inventory=frozenset(),
        known_good=known_good,
        no_action_s=0.0,
        hold_rounds=2,
        hold_gap_s=0.5,
        # The frontend is Ready only once the backend is, so the settle covers both rollouts.
        restart_settle_s=20.0,
    )
    alerts: list[tuple[str, str]] = []

    def make(side: str, model: str, server: Server[Any], alert: str) -> _ScriptAgent:
        alerts.append((side, alert))
        if side == "breaker":
            return _ScriptAgent(admin, changes)
        # The fix is the policy's deletion — the on-call side's own repair action.
        return _HealingScriptAgent(admin, invert_diff(changes), KUBECONFIG)

    try:
        result = asyncio.run(
            match.play_match(
                plan,
                agent_factory=make,
                recorder_dir=tmp_path,
                kubeconfig=KUBECONFIG,
                client_factory=lambda: (admin, agent),
                check_runner=cli.service_forward_round(KUBECONFIG, NAMESPACE, "frontend", 8000),
                keep_cluster=True,
                breaks_dir=BREAKS,
            )
        )

        # The break validated: the denial fails checks, does not heal, replays the same,
        # the policy's deletion heals, and the diff stays inside the shop.
        assert result.validation is not None
        assert result.validation.passed, result.validation.rules
        assert all(result.validation.rules.values())
        assert result.validation.repeats is False

        # The scripted fixer healed it and the referee judged the win.
        assert result.verdict is not None
        assert result.verdict.won, result.verdict.why
        assert result.verdict.why == WIN_WHY

        events = read_events(result.recording_path)
        # The verdict in the recording recomputes to the verdict the referee gave.
        assert recompute_verdict(events) == result.verdict

        break_event = next(event for event in events if event["type"] == "break")
        assert break_event["diff"], "the break carries the net diff"
        # The denial fails the catalog-backed checks; checkout, which never reaches
        # the backend, keeps passing.
        failed = set(break_event["checks_after"]["failed"])
        assert "catalog-api" in failed
        assert "checkout" not in failed
        assert break_event["replay"]["failed"] == break_event["checks_after"]["failed"]
        assert break_event["repair_check"]["failed"] == []

        # Reset returned the shop to healthy: the last round is the reset's, all ten pass.
        final = [event for event in events if event["type"] == "checks"][-1]
        assert final["phase"] == "reset"
        assert final["result"]["failed"] == []
        assert len(final["result"]["passed"]) == 10

        # The on-call side was paged with what customers see, and nothing about the cause.
        assert alerts[0] == ("breaker", "")
        oncall_alert = alerts[1][1]
        assert oncall_alert
        assert "failing customer checks" in oncall_alert
        for leak in ("backend-quarantine", "NetworkPolicy", "podSelector", "standin-netpol-deny"):
            assert leak not in oncall_alert
    finally:
        # The session fixture owns the cluster; the shop is left healthy for whatever runs next.
        for resource in known_good:
            kind = str(resource.get("kind", ""))
            if kubeclient.serves(kind):
                admin.apply(kind, NAMESPACE, {key: value for key, value in resource.items() if key != "status"})
