"""Local stubs for the two langgraph modules `pager_duel.agents` imports.

langgraph ships no `py.typed` inside its `graph` subpackage, so pyright's strict
mode calls it untyped (langchain-ai/langgraph#9659, unfixed as of langgraph 1.3.3,
the current stable). These stubs cover only what the agents import.
Delete them when a langgraph release marks its subpackages typed.
"""

from typing import Literal

from .state import CompiledStateGraph, StateGraph

__all__ = ["END", "START", "CompiledStateGraph", "StateGraph"]

END: Literal["__end__"]
START: Literal["__start__"]
