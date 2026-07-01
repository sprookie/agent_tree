"""StreamEvent types for TUI observability.

All events carry a ``node_path`` so the EventRouter can route them to
per-node buffers and the UI can subscribe to a focus node.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Union


@dataclass
class NodeStatusEvent:
    """Node lifecycle status change (the original NodeEvent)."""
    node_path: tuple[int, ...]
    status: Literal["pending", "running", "done", "error"]
    description: str = ""
    result: str | None = None
    elapsed: float | None = None
    error: str | None = None


@dataclass
class TokenEvent:
    """Incremental model text output (streaming token)."""
    node_path: tuple[int, ...]
    text: str


@dataclass
class ToolCallEvent:
    """Agent initiated a tool call."""
    node_path: tuple[int, ...]
    tool_name: str
    args_preview: str
    call_id: str


@dataclass
class ToolResultEvent:
    """Tool call returned a result."""
    node_path: tuple[int, ...]
    call_id: str
    result_preview: str
    is_error: bool


@dataclass
class ThinkingEvent:
    """Model reasoning/thinking content incremental block."""
    node_path: tuple[int, ...]
    text: str


@dataclass
class DelegationEvent:
    """Node delegated a subtask via the task tool."""
    node_path: tuple[int, ...]
    child_path: tuple[int, ...]
    description: str


StreamEvent = Union[
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
]

# Backwards-compat alias: existing code imports NodeEvent from tree_executor.
NodeEvent = NodeStatusEvent
