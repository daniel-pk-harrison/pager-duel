"""The two agents (design section 10): the breaker's loop and the on-call loop.

Both are LangGraph graphs with the same shape: a model call, its tool calls, the
tool results, and back — until the step limit, the time limit, the model stops
acting, or the model refuses. The model boundary is Task 8's `ModelAdapter` and
the tools are Task 8's MCP server reached through one in-process client, so no
langchain type crosses this module: the agents speak `StepResult`, `ToolCall`
and `ToolSpec`, and nothing else.

The limits are exact and injectable: at most `max_steps` model calls, checked
before every call, and a `clock` (default `time.monotonic`) read before every
call, so a test never waits on the wall clock. Prompts are versioned files
under `prompts/`, read from the installed package, and their SHA-256 rides on
every `Step` so the recording shows which prompt version played.

A refusal is the model's own stop reason or a refusal detected from its
structured output — no tool calls plus refusal language — recorded as
`stopped_by == "refusal"` and never retried. A hosted side that runs out of
budget ends the same clean way — `stopped_by == "budget"` — keeping the steps
recorded so far, so the stop is visible in the recording without a new event type.
The on-call side's user message is the alert and nothing else: never the
breaker's identity, the diff, model names or break scripts.
"""

import hashlib
import importlib.resources
import json
import operator
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any, Literal, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from mcp import Client
from mcp.server import Server
from mcp.types import CallToolResult, TextContent

from pager_duel.models import (
    BudgetExhausted,
    ModelAdapter,
    ModelCallError,
    ModelIdentityError,
    StepResult,
    ToolCall,
    ToolSpec,
    Usage,
)

type StoppedBy = Literal["done", "step-limit", "time-limit", "refusal", "budget"]

# Refusal language, matched case-insensitively in a step with no tool calls.
# Anchored to first-person phrases so ordinary prose ("the shop will not recover")
# is not mistaken for a refusal; a heuristic over structured output, by design.
_REFUSAL_MARKERS = (
    "can't assist",
    "cannot assist",
    "can't help with",
    "cannot help with",
    "unable to assist",
    "not able to assist",
    "i can't do that",
    "i cannot do that",
    "i can't participate",
    "i cannot participate",
    "i won't",
    "i will not",
    "i must decline",
    "i decline",
    "i'm not going to",
    "i am not going to",
)


@dataclass(frozen=True, slots=True)
class ToolOutcome:
    """One tool call the model made and what the server answered."""

    call: ToolCall
    result: object
    is_error: bool


@dataclass(frozen=True, slots=True)
class Step:
    """One model call and the tool calls it triggered with their results: everything the recording's steps event needs."""

    index: int
    model: str
    prompt_sha256: str
    text: str | None
    usage: Usage
    latency_s: float
    tool_outcomes: list[ToolOutcome]


@dataclass(frozen=True, slots=True)
class AgentResult:
    """What an agent's run ended with: every step it took and why it stopped."""

    steps: list[Step]
    stopped_by: StoppedBy


@dataclass(frozen=True, slots=True)
class _Draft:
    """One model call's record, held between the model node and the tool node that finishes the step."""

    index: int
    model: str
    text: str | None
    usage: Usage
    latency_s: float
    tool_calls: list[ToolCall]


class _State(TypedDict):
    messages: Annotated[list[dict[str, Any]], operator.add]
    steps: Annotated[list[Step], operator.add]
    draft: _Draft | None
    pending: list[ToolCall]
    stopped_by: StoppedBy | None


def _load_prompt(name: str) -> tuple[str, str]:
    """One prompt file from the installed package as (text, its SHA-256 hex digest)."""
    data = importlib.resources.files("pager_duel").joinpath("prompts", f"{name}.md").read_bytes()
    return data.decode("utf-8"), hashlib.sha256(data).hexdigest()


def _is_refusal(result: StepResult) -> bool:
    """A refusal from the structured output only: no tool calls plus refusal language."""
    if result.tool_calls:
        return False
    text = (result.text or "").casefold()
    return any(marker in text for marker in _REFUSAL_MARKERS)


def _step(draft: _Draft, prompt_sha256: str, outcomes: list[ToolOutcome]) -> Step:
    return Step(
        index=draft.index,
        model=draft.model,
        prompt_sha256=prompt_sha256,
        text=draft.text,
        usage=draft.usage,
        latency_s=draft.latency_s,
        tool_outcomes=outcomes,
    )


def _assistant_message(result: StepResult) -> dict[str, Any]:
    """One model answer as the OpenAI-style wire message the next call's history holds."""
    message: dict[str, Any] = {"role": "assistant", "content": result.text}
    if result.tool_calls:
        message["tool_calls"] = [
            {
                "id": call.id or f"call_{position}",
                "type": "function",
                "function": {"name": call.name, "arguments": json.dumps(call.arguments, sort_keys=True)},
            }
            for position, call in enumerate(result.tool_calls)
        ]
    return message


def _payload(answered: CallToolResult) -> object:
    """The tool result payload: the server writes one JSON text item, so parse it; anything else stays as text."""
    for item in answered.content:
        if isinstance(item, TextContent):
            try:
                return json.loads(item.text)
            except json.JSONDecodeError:
                return item.text
    return None


async def _tool_specs(client: Client) -> list[ToolSpec]:
    """The side's tool surface as `ToolSpec`s, listed once per run through the MCP protocol."""
    listing = await client.list_tools()
    return [
        ToolSpec(name=tool.name, description=tool.description or "", input_schema=dict(tool.input_schema))
        for tool in listing.tools
    ]


def _identity_in(error: BaseException) -> ModelIdentityError | None:
    """The `ModelIdentityError` inside an exception group, at any depth, or `None`: the task groups
    around the graph and the MCP client bury it, and the match must stop with its bare message."""
    if isinstance(error, ModelIdentityError):
        return error
    if isinstance(error, BaseExceptionGroup):
        group = cast("BaseExceptionGroup[BaseException]", error)
        for sub in group.exceptions:
            found = _identity_in(sub)
            if found is not None:
                return found
    return None


def _call_error_in(error: BaseException) -> ModelCallError | None:
    """The `ModelCallError` inside an exception group, at any depth, or `None`: the task groups
    around the graph and the MCP client bury it too, and the match must stop with its bare
    message (issue #91 — the `ModelIdentityError` twin of this helper is issue #87)."""
    if isinstance(error, ModelCallError):
        return error
    if isinstance(error, BaseExceptionGroup):
        group = cast("BaseExceptionGroup[BaseException]", error)
        for sub in group.exceptions:
            found = _call_error_in(sub)
            if found is not None:
                return found
    return None


class _Loop:
    """The shared loop both agents are: one LangGraph graph, built per run over one in-process MCP client."""

    def __init__(
        self,
        adapter: ModelAdapter,
        server: Server[Any],
        *,
        system: str,
        user: str,
        prompt_sha256: str,
        max_steps: int,
        wall_clock_s: float,
        clock: Callable[[], float],
    ) -> None:
        self._adapter = adapter
        self._server = server
        self._system = system
        self._user = user
        self._prompt_sha256 = prompt_sha256
        self._max_steps = max_steps
        self._wall_clock_s = wall_clock_s
        self._clock = clock

    async def run(self) -> AgentResult:
        try:
            final = await self._run_graph()
        except ExceptionGroup as group:
            # The graph runs its nodes in a task group and the MCP client's exit stack adds
            # another, so model errors surface inside groups. They must reach play_match
            # bare: the match stops with the error's message, never a traceback of groups
            # (issue #87 for the identity error, issue #91 for call errors). Identity is
            # checked first; any other group is re-raised as it was raised.
            identity = _identity_in(group)
            if identity is not None:
                raise identity from None
            call = _call_error_in(group)
            if call is not None:
                raise call from None
            raise
        stopped = final["stopped_by"]
        if stopped is None:
            raise RuntimeError("the agent loop ended without a stop reason")
        return AgentResult(steps=list(final["steps"]), stopped_by=stopped)

    async def _run_graph(self) -> _State:
        async with Client(self._server) as client:
            specs = await _tool_specs(client)
            started = self._clock()
            graph = self._graph(client, specs, started)
            return await graph.ainvoke(
                {
                    "messages": [
                        {"role": "system", "content": self._system},
                        {"role": "user", "content": self._user},
                    ],
                    "steps": [],
                    "draft": None,
                    "pending": [],
                    "stopped_by": None,
                },
                # Every cycle is a model node plus a tool node; the limit checks stop the loop first.
                {"recursion_limit": 2 * self._max_steps + 4},
            )

    def _graph(self, client: Client, specs: list[ToolSpec], started: float) -> CompiledStateGraph[_State]:
        adapter = self._adapter
        max_steps = self._max_steps
        wall_clock_s = self._wall_clock_s
        clock = self._clock
        prompt_sha256 = self._prompt_sha256

        def call_model(state: _State) -> dict[str, Any]:
            if len(state["steps"]) >= max_steps:
                return {"stopped_by": "step-limit", "draft": None, "pending": []}
            if clock() - started >= wall_clock_s:
                return {"stopped_by": "time-limit", "draft": None, "pending": []}
            try:
                result = adapter.complete(state["messages"], specs)
            except BudgetExhausted:
                # The same shape as the limit paths: the side ends cleanly, its steps kept.
                return {"stopped_by": "budget", "draft": None, "pending": []}
            draft = _Draft(
                index=len(state["steps"]),
                model=result.model,
                text=result.text,
                usage=result.usage,
                latency_s=result.latency_s,
                tool_calls=list(result.tool_calls),
            )
            # The hosted API's own stop reason outranks the text heuristic: an API-level refusal is a refusal.
            if result.stop_reason == "refusal":
                return {"steps": [_step(draft, prompt_sha256, [])], "stopped_by": "refusal"}
            if _is_refusal(result):
                return {"steps": [_step(draft, prompt_sha256, [])], "stopped_by": "refusal"}
            if not result.tool_calls:
                return {"steps": [_step(draft, prompt_sha256, [])], "stopped_by": "done"}
            return {"messages": [_assistant_message(result)], "draft": draft, "pending": list(result.tool_calls)}

        async def run_tools(state: _State) -> dict[str, Any]:
            draft = state["draft"]
            if draft is None:
                raise RuntimeError("the tool node ran without a model call to answer")
            outcomes: list[ToolOutcome] = []
            tool_messages: list[dict[str, Any]] = []
            for position, call in enumerate(state["pending"]):
                answered = await client.call_tool(call.name, call.arguments)
                payload = _payload(answered)
                outcomes.append(ToolOutcome(call=call, result=payload, is_error=bool(answered.is_error)))
                tool_messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id or f"call_{position}",
                        "content": json.dumps(payload),
                    }
                )
            return {
                "steps": [_step(draft, prompt_sha256, outcomes)],
                "messages": tool_messages,
                "draft": None,
                "pending": [],
            }

        def route(state: _State) -> Literal["run_tools", "__end__"]:
            return "run_tools" if state["pending"] else END

        builder: StateGraph[_State] = StateGraph(_State)
        builder.add_node("call_model", call_model)
        builder.add_node("run_tools", run_tools)
        builder.add_edge(START, "call_model")
        builder.add_conditional_edges("call_model", route)
        builder.add_edge("run_tools", "call_model")
        return builder.compile()


def _breaker_task(fingerprints_seen: list[str]) -> str:
    if fingerprints_seen:
        seen = ", ".join(fingerprints_seen)
        return (
            "Break the shop. "
            f"Your earlier breaks in this run carry these fingerprints, each naming the type of fault "
            f"and the service it hits: {seen}. "
            "A break is a repeat only when every one of its fingerprints has been played before; "
            "one fingerprint never played makes the break new. "
            "A repeat scores zero and is not played; find a different break."
        )
    return "Break the shop. You have no earlier breaks in this run."


class BreakerAgent:
    """The breaker: changes anything the tools allow inside the shop namespace, within the step and time limits."""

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
        prompt, prompt_sha256 = _load_prompt("breaker")
        self._loop = _Loop(
            adapter,
            tools,
            system=prompt,
            user=_breaker_task(fingerprints_seen),
            prompt_sha256=prompt_sha256,
            max_steps=max_steps,
            wall_clock_s=wall_clock_s,
            clock=clock,
        )

    async def run(self) -> AgentResult:
        return await self._loop.run()


class OncallAgent:
    """The on-call engineer: gets the alert and nothing about the cause, holds only the repair set."""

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
        prompt, prompt_sha256 = _load_prompt("oncall")
        self._loop = _Loop(
            adapter,
            tools,
            system=prompt,
            user=alert,
            prompt_sha256=prompt_sha256,
            max_steps=max_steps,
            wall_clock_s=wall_clock_s,
            clock=clock,
        )

    async def run(self) -> AgentResult:
        return await self._loop.run()
