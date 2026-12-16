"""The two agents over a scripted fake adapter and an in-process MCP tool server.

No model, no cluster and no network of any kind: the fake adapter is the only
model, and the fake Kubernetes client and monitoring reader stand in for
Tasks 10 and 14. The prompts are read from the installed package through
`importlib.resources`, so these tests also prove the built wheel carries them.
"""

import hashlib
import importlib.resources
import json
from typing import Any

import pytest
from mcp.server import Server

from pager_duel.agents import BreakerAgent, OncallAgent
from pager_duel.models import StepResult, ToolCall, Usage
from pager_duel.tools import make_server

NS = "shop"
INVENTORY = frozenset({"Deployment/otel-collector"})

ALERT = "Checkout is failing for 1 in 10 customers: the checkout route answers 503."

# What must never reach the on-call side: a diff fragment, model names and a break-script detail.
LEAKS = ("targetPort", "qwen4-35b", "claude-opus-5-5", "standin-wrong-port", '{"op": "update"')


def _answer(*, text: str | None = None, calls: tuple[tuple[str, dict[str, Any]], ...] = ()) -> StepResult:
    return StepResult(
        text=text,
        tool_calls=[ToolCall(id=f"call_{i}", name=name, arguments=args) for i, (name, args) in enumerate(calls)],
        usage=Usage(input_tokens=10, output_tokens=5),
        latency_s=0.01,
        model="fake-model",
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


class FakeClock:
    """A wall clock the test moves by hand; the fake adapter advances it per model call."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeKubeClient:
    """Serves one deployment and records every call."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, ...]] = []

    def get(self, kind: str, namespace: str, name: str) -> dict[str, Any] | None:
        self.calls.append(("get", kind, namespace, name))
        return {"kind": kind, "metadata": {"name": name, "namespace": namespace}}

    def list(self, kind: str, namespace: str) -> list[dict[str, Any]]:
        self.calls.append(("list", kind, namespace))
        return []

    def apply(self, kind: str, namespace: str, resource: dict[str, Any]) -> None:
        self.calls.append(("apply", kind, namespace, resource))

    def patch(self, kind: str, namespace: str, name: str, patch: dict[str, Any]) -> None:
        self.calls.append(("patch", kind, namespace, name, patch))

    def delete(self, kind: str, namespace: str, name: str) -> None:
        self.calls.append(("delete", kind, namespace, name))

    def restore(self, kind: str, namespace: str, name: str) -> None:
        self.calls.append(("restore", kind, namespace, name))

    def logs(self, namespace: str, name: str, container: str | None = None) -> str:
        self.calls.append(("logs", namespace, name, container))
        return ""

    def events(self, namespace: str, name: str | None = None) -> list[dict[str, Any]]:
        self.calls.append(("events", namespace, name))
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
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=["misrouted-port"], max_steps=3, clock=clock)
    result = await agent.run()
    assert result.stopped_by == "step-limit"
    assert len(result.steps) == 3
    assert len(adapter.received) == 3
    # The breaker is shown its earlier fingerprints before it plays.
    assert "misrouted-port" in json.dumps(adapter.received[0])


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
async def test_prompt_version_is_in_every_step() -> None:
    """Every step carries the SHA-256 of its prompt file, read from the installed package."""
    adapter = FakeAdapter([_answer(text="Done; the shop is broken.")])
    agent = BreakerAgent(adapter, _breaker_server(), fingerprints_seen=[])
    result = await agent.run()
    assert result.stopped_by == "done"
    data = importlib.resources.files("pager_duel").joinpath("prompts", "breaker.md").read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    assert result.steps
    assert all(step.prompt_sha256 == digest for step in result.steps)
    # Both prompts state plainly that this is an authorized exercise on a test cluster.
    text = data.decode("utf-8").casefold()
    assert "authorized" in text
    assert "test cluster" in text
    oncall_data = importlib.resources.files("pager_duel").joinpath("prompts", "oncall.md").read_bytes()
    oncall_text = oncall_data.decode("utf-8").casefold()
    assert "authorized" in oncall_text
    assert "test cluster" in oncall_text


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
