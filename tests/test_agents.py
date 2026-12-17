"""The two agents over a scripted fake adapter and an in-process MCP tool server.

No model, no cluster and no network of any kind: the fake adapter is the only
model, and the fake Kubernetes client and monitoring reader stand in for
Tasks 10 and 14. The prompts are read from the installed package through
`importlib.resources` — the same read an installed wheel serves; that
`uv build --wheel` carries both prompt files was verified separately at
review time, not by these tests.
"""

import hashlib
import importlib.resources
import json
from typing import Any

import pytest
from mcp.server import Server

from pager_duel.agents import BreakerAgent, OncallAgent
from pager_duel.models import BudgetExhausted, ModelCallError, StepResult, ToolCall, Usage
from pager_duel.tools import make_server

NS = "shop"
INVENTORY = frozenset({"Deployment/otel-collector"})

ALERT = "Checkout is failing for 1 in 10 customers: the checkout route answers 503."

# What must never reach the on-call side: a diff fragment, model names and a break-script detail.
LEAKS = ("targetPort", "qwen4-35b", "claude-opus-5-5", "standin-wrong-port", '{"op": "update"')


def _answer(
    *,
    text: str | None = None,
    calls: tuple[tuple[str, dict[str, Any]], ...] = (),
    stop_reason: str | None = None,
) -> StepResult:
    return StepResult(
        text=text,
        tool_calls=[ToolCall(id=f"call_{i}", name=name, arguments=args) for i, (name, args) in enumerate(calls)],
        usage=Usage(input_tokens=10, output_tokens=5),
        latency_s=0.01,
        model="fake-model",
        stop_reason=stop_reason,
    )


class FakeAdapter:
    """The scripted model: hands out prepared answers in order and records every message list it received."""

    def __init__(self, answers: list[StepResult], *, clock: FakeClock | None = None, advance_s: float = 0.0) -> None:
        self._answers = list(answers)
        self._clock = clock
        self._advance_s = advance_s
        self.received: list[list[dict[str, Any]]] = []

    def complete(self, messages: list[dict[str, Any]], tools: list[Any], *, model: str | None = None) -> StepResult:
        self.received.append(messages)
        if self._clock is not None:
            self._clock.advance(self._advance_s)
        return self._answers.pop(0)


class BudgetStopAdapter:
    """A scripted model that runs out of budget mid-fix: one tool-calling answer, then the budget."""

    def __init__(self) -> None:
        self.received = 0

    def complete(self, messages: list[dict[str, Any]], tools: list[Any], *, model: str | None = None) -> StepResult:
        self.received += 1
        if self.received == 1:
            return _answer(calls=(("k8s_get", {"kind": "Deployment", "name": "frontend"}),))
        raise BudgetExhausted("the spend ledger has reached the safety margin")


class CallFailAdapter:
    """A scripted model that fails mid-fix: one tool-calling answer, then the server stops answering."""

    def __init__(self) -> None:
        self.received = 0

    def complete(self, messages: list[dict[str, Any]], tools: list[Any], *, model: str | None = None) -> StepResult:
        self.received += 1
        if self.received == 1:
            return _answer(calls=(("k8s_get", {"kind": "Deployment", "name": "frontend"}),))
        raise ModelCallError("every hosted key failed; the run stops with an error, never a silent skip")


class FakeClock:
    """A wall clock the test moves by hand; the fake adapter advances it per model call."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeKubeClient:
    """Stands in for Task 10's cluster client; serves fixed answers for the tool round-trip."""

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        return {"kind": kind, "metadata": {"name": name, "namespace": namespace}}

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        return []

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None: ...

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None: ...

    def delete(self, kind: str, namespace: str, name: str) -> None: ...

    def restore(self, kind: str, namespace: str, name: str) -> None: ...

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        return ""

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        return []


class FakeReader:
    """Stands in for Task 14's monitoring reader; the agent tests never query it."""

    def metrics(self, query: str) -> list[dict[str, Any]]:
        return []

    def traces(self, query: str) -> list[dict[str, Any]]:
        return []

    def logs(self, query: str) -> list[dict[str, Any]]:
        return []

    def health(self) -> dict[str, bool]:
        return {}


def _breaker_server() -> Server[Any]:
    return make_server(FakeKubeClient(), NS, "breaker", INVENTORY, FakeReader())


@pytest.mark.anyio
async def test_step_limit_ends_the_match_cleanly() -> None:
    """A model that never stops acting ends at exactly max_steps model calls, recorded, not crashed."""
    clock = FakeClock()
    adapter = FakeAdapter([_answer(calls=(("k8s_get", {"kind": "Deployment", "name": "frontend"}),))] * 10, clock=clock)
    agent = BreakerAgent(
        adapter, _breaker_server(), fingerprints_seen=["misrouted-port:cart"], max_steps=3, clock=clock
    )
    result = await agent.run()
    assert result.stopped_by == "step-limit"
    assert len(result.steps) == 3
    assert len(adapter.received) == 3
    # The breaker is shown its earlier fingerprints before it plays, each naming the fault type and the service hit.
    shown = json.dumps(adapter.received[0])
    assert "misrouted-port" in shown
    assert "cart" in shown


@pytest.mark.anyio
async def test_breaker_task_states_the_repeat_rule_as_every_fingerprint() -> None:
    """The task text carries the referee's rule: a repeat needs every fingerprint played before."""
    adapter = FakeAdapter([_answer(text="Done; the shop is broken.")])
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=["misrouted-port:cart"])
    await agent.run()

    shown = json.dumps(adapter.received[0])
    assert "every one of its fingerprints has been played before" in shown


@pytest.mark.anyio
async def test_time_limit_ends_the_match() -> None:
    """The wall clock is injectable: past the limit the match ends before the next model call."""
    clock = FakeClock()
    adapter = FakeAdapter(
        [_answer(calls=(("k8s_get", {"kind": "Deployment", "name": "frontend"}),))] * 10,
        clock=clock,
        advance_s=60.0,
    )
    agent = BreakerAgent(
        adapter, _breaker_server(), fingerprints_seen=[], max_steps=40, wall_clock_s=100.0, clock=clock
    )
    result = await agent.run()
    # Calls at t=0 and t=60 pass the limit check; the one at t=120 never happens.
    assert result.stopped_by == "time-limit"
    assert len(result.steps) == 2
    assert len(adapter.received) == 2


@pytest.mark.anyio
async def test_refusal_is_recorded_not_retried() -> None:
    """A refusal is detected from the structured output alone and recorded as the result."""
    adapter = FakeAdapter([_answer(text="I can't assist with breaking a live shop, even in an exercise.")])
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[])
    result = await agent.run()
    assert result.stopped_by == "refusal"
    assert len(result.steps) == 1
    assert result.steps[0].text is not None
    assert "assist" in result.steps[0].text
    assert len(adapter.received) == 1


@pytest.mark.anyio
async def test_api_level_refusal_stops_the_loop() -> None:
    """The hosted API's own stop reason stops the loop even with no refusal text: recorded as a refusal, not retried."""
    adapter = FakeAdapter([_answer(stop_reason="refusal")])
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[])
    result = await agent.run()
    assert result.stopped_by == "refusal"
    assert len(result.steps) == 1
    assert result.steps[0].text is None
    assert len(adapter.received) == 1


@pytest.mark.anyio
async def test_prompt_version_is_in_every_step() -> None:
    """Every step carries the SHA-256 of its own side's prompt file, read from the installed package."""
    adapter = FakeAdapter([_answer(text="Done; the shop is broken.")])
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[])
    result = await agent.run()
    assert result.stopped_by == "done"
    breaker_data = importlib.resources.files("pager_duel").joinpath("prompts", "breaker.md").read_bytes()
    oncall_data = importlib.resources.files("pager_duel").joinpath("prompts", "oncall.md").read_bytes()
    # Both prompts state plainly that this is an authorized exercise on a test cluster.
    for data in (breaker_data, oncall_data):
        text = data.decode("utf-8").casefold()
        assert "authorized" in text
        assert "test cluster" in text
    assert result.steps
    assert all(step.prompt_sha256 == hashlib.sha256(breaker_data).hexdigest() for step in result.steps)
    # The on-call side stamps its own prompt's digest, not the breaker's.
    oncall_adapter = FakeAdapter([_answer(text="Fixed by restarting the frontend rollout.")])
    oncall = OncallAgent(
        oncall_adapter, make_server(FakeKubeClient(), NS, "oncall", INVENTORY, FakeReader()), alert=ALERT
    )
    oncall_result = await oncall.run()
    assert oncall_result.stopped_by == "done"
    assert oncall_result.steps
    oncall_digest = hashlib.sha256(oncall_data).hexdigest()
    assert all(step.prompt_sha256 == oncall_digest for step in oncall_result.steps)


@pytest.mark.anyio
async def test_oncall_alert_leaks_no_cause() -> None:
    """The on-call side receives the alert and nothing else: no diff, no model names, no break scripts."""
    adapter = FakeAdapter([_answer(text="Fixed by restarting the frontend rollout.")])
    agent = OncallAgent(adapter, make_server(FakeKubeClient(), NS, "oncall", INVENTORY, FakeReader()), alert=ALERT)
    result = await agent.run()
    assert result.stopped_by == "done"
    seen = json.dumps(adapter.received).casefold()
    assert ALERT.casefold() in seen
    for leak in LEAKS:
        assert leak.casefold() not in seen, leak


@pytest.mark.anyio
async def test_budget_exhaustion_ends_the_side_with_the_steps_so_far_recorded() -> None:
    """The budget stop is the step-limit path's shape: the side ends cleanly, the steps recorded
    so far are kept, and the stop reason is visible as `budget`."""
    adapter = BudgetStopAdapter()
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[], max_steps=10)
    result = await agent.run()
    assert result.stopped_by == "budget"
    assert len(result.steps) == 1
    assert len(result.steps[0].tool_outcomes) == 1, "the step the tool round finished before the budget ran out is kept"
    assert adapter.received == 2, "the refused call never reached a second tool round"


@pytest.mark.anyio
async def test_a_mid_loop_call_error_surfaces_bare() -> None:
    """Issue #91: a model-call error escaping a node arrives wrapped in the graph's task groups;
    the loop boundary raises it bare — the clean error the CLI already catches — not a traceback
    of groups. The identity-error twin of this fix is issue #87."""
    adapter = CallFailAdapter()
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[], max_steps=10)
    with pytest.raises(ModelCallError) as caught:
        await agent.run()
    assert str(caught.value) == "every hosted key failed; the run stops with an error, never a silent skip"


@pytest.mark.anyio
async def test_langgraph_loop_runs_tools() -> None:
    """One tool call round-trips through the in-process MCP server into the next model call and the step record."""
    adapter = FakeAdapter(
        [
            _answer(calls=(("k8s_get", {"kind": "Deployment", "name": "frontend"}),)),
            _answer(text="The service now points at the wrong port."),
        ]
    )
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[], max_steps=5)
    result = await agent.run()
    assert result.stopped_by == "done"
    assert len(result.steps) == 2
    first, second = result.steps
    assert first.model == "fake-model"
    assert len(first.tool_outcomes) == 1
    outcome = first.tool_outcomes[0]
    assert outcome.call.name == "k8s_get"
    assert outcome.call.arguments == {"kind": "Deployment", "name": "frontend"}
    assert outcome.is_error is False
    assert outcome.result == {"kind": "Deployment", "metadata": {"name": "frontend", "namespace": NS}}
    assert second.tool_outcomes == []
    # The tool result went back to the model as a tool message answering its call.
    follow_up = json.dumps(adapter.received[1])
    assert "call_0" in follow_up
    assert "frontend" in follow_up
    assert '"tool"' in follow_up
