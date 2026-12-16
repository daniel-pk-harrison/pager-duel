"""Local stubs for the two langgraph modules `pager_duel.agents` imports.

`langgraph` is a namespace package and pyright ignores its top-level `py.typed`
for `langgraph.graph`, so strict pyright reports missing type stubs there; the
real inline types also leak `Unknown` fragments from langgraph's own overload
signatures (langchain-ai/langgraph#9659, open as of langgraph 1.3.3, the
current stable). These stubs cover only what the agents import.
Delete them when a langgraph release fixes #9659.
"""

from typing import Literal

from .state import CompiledStateGraph, StateGraph

__all__ = ["END", "START", "CompiledStateGraph", "StateGraph"]

END: Literal["__end__"]
START: Literal["__start__"]
