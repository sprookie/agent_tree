from __future__ import annotations

import asyncio
import pytest

from langchain_core.messages import AIMessageChunk, ToolMessage

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
)
from agent_tree.tree_executor import TreeExecutor


def _mk_chunk(content="", tool_calls=None, additional_kwargs=None, mtype="ai"):
    """Build a fake (msg, metadata) chunk like langgraph 'messages' mode."""
    if mtype == "tool":
        msg = ToolMessage(content=content, tool_call_id="call_x", name="execute")
    else:
        msg = AIMessageChunk(
            content=content,
            tool_calls=tool_calls or [],
            additional_kwargs=additional_kwargs or {},
        )
    return (msg, {"langgraph_node": "model"})


def test_parse_token_content_emits_token_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content="Hello")[0], {})
    assert any(isinstance(e, TokenEvent) and e.text == "Hello" for e in events)


def test_parse_empty_content_emits_nothing():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content="")[0], {})
    assert events == []


def test_parse_tool_call_emits_tool_call_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    tcs = [{"name": "execute", "args": {"cmd": "find ."}, "id": "call_1"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs)[0], {})
    tc_events = [e for e in events if isinstance(e, ToolCallEvent)]
    assert len(tc_events) == 1
    assert tc_events[0].tool_name == "execute"
    assert tc_events[0].call_id == "call_1"
    assert "find" in tc_events[0].args_preview


def test_parse_task_tool_call_emits_delegation_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=2)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    tcs = [{"name": "task", "args": {"description": "analyze I/O"}, "id": "call_2"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs)[0], {"pending_child_path": (0,)})
    deleg = [e for e in events if isinstance(e, DelegationEvent)]
    assert len(deleg) == 1
    assert deleg[0].child_path == (0,)
    assert deleg[0].description == "analyze I/O"


def test_parse_tool_message_emits_tool_result_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ex._dispatch_chunk((), _mk_chunk(content="12 files", mtype="tool")[0], {})
    tr = [e for e in events if isinstance(e, ToolResultEvent)]
    assert len(tr) == 1
    assert tr[0].result_preview == "12 files"
    assert tr[0].is_error is False


def test_parse_reasoning_content_emits_thinking_event():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    ak = {"reasoning_content": "let me think..."}
    ex._dispatch_chunk((), _mk_chunk(additional_kwargs=ak)[0], {})
    th = [e for e in events if isinstance(e, ThinkingEvent)]
    assert len(th) == 1
    assert th[0].text == "let me think..."


def test_args_preview_truncates_to_100_chars():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    long_cmd = "x" * 200
    tcs = [{"name": "execute", "args": {"cmd": long_cmd}, "id": "c"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs)[0], {})
    tc = next(e for e in events if isinstance(e, ToolCallEvent))
    assert len(tc.args_preview) == 100


def test_result_preview_truncates_to_200_chars():
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    long_result = "y" * 500
    ex._dispatch_chunk((), _mk_chunk(content=long_result, mtype="tool")[0], {})
    tr = next(e for e in events if isinstance(e, ToolResultEvent))
    assert len(tr.result_preview) == 200


def test_parse_tool_call_with_empty_name_emits_nothing():
    """langgraph streams tool_calls incrementally — later chunks have empty name."""
    ex = TreeExecutor("openai:deepseek-v4-flash", max_depth=1)
    events: list = []
    ex._emit = lambda ev: events.append(ev)  # type: ignore
    tcs = [{"name": "", "args": {"cmd": "find ."}, "id": "call_1"}]
    ex._dispatch_chunk((), _mk_chunk(tool_calls=tcs)[0], {})
    tc_events = [e for e in events if isinstance(e, ToolCallEvent)]
    assert len(tc_events) == 0
