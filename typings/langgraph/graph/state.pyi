"""Stub of `langgraph.graph.state`, covering only the calls `pager_duel.agents` makes.

See the note in `__init__.pyi` for why these stubs exist and when to delete them.
"""

from collections.abc import Callable, Mapping
from typing import Any

class CompiledStateGraph[S]:
    """A compiled graph; `ainvoke` runs it to its end and returns the final state."""

    async def ainvoke(self, input: S, config: Mapping[str, Any] | None = None) -> S: ...

class StateGraph[S]:
    """The graph builder; the agents build one graph per run."""

    def __init__(self, state_schema: type[S]) -> None: ...
    def add_node(self, node: str, action: Callable[..., Any]) -> StateGraph[S]: ...
    def add_edge(self, start: str, end: str) -> StateGraph[S]: ...
    def add_conditional_edges(self, source: str, path: Callable[..., Any]) -> StateGraph[S]: ...
    def compile(self) -> CompiledStateGraph[S]: ...
