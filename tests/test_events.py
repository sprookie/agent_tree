from __future__ import annotations

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
    StreamEvent,
    NodeEvent,
)


def test_node_status_event_fields():
    ev = NodeStatusEvent(node_path=(0,), status="running", description="hi")
    assert ev.node_path == (0,)
    assert ev.status == "running"
    assert ev.description == "hi"
    assert ev.elapsed is None
    assert ev.error is None


def test_token_event():
    ev = TokenEvent(node_path=(0, 1), text="hello")
    assert ev.node_path == (0, 1)
    assert ev.text == "hello"


def test_tool_call_event():
    ev = ToolCallEvent(
        node_path=(),
        tool_name="execute",
        args_preview="find .",
        call_id="call_123",
    )
    assert ev.tool_name == "execute"
    assert ev.call_id == "call_123"


def test_tool_result_event():
    ev = ToolResultEvent(
        node_path=(),
        call_id="call_123",
        result_preview="12 files",
        is_error=False,
    )
    assert ev.is_error is False


def test_thinking_event():
    ev = ThinkingEvent(node_path=(0,), text="reasoning...")
    assert ev.text == "reasoning..."


def test_delegation_event():
    ev = DelegationEvent(
        node_path=(0,),
        child_path=(0, 0),
        description="analyze I/O",
    )
    assert ev.child_path == (0, 0)


def test_node_event_is_alias_for_node_status_event():
    assert NodeEvent is NodeStatusEvent


def test_stream_event_union_accepts_all():
    events: list[StreamEvent] = [
        NodeStatusEvent(node_path=(), status="running"),
        TokenEvent(node_path=(), text="x"),
        ToolCallEvent(node_path=(), tool_name="t", args_preview="", call_id="c"),
        ToolResultEvent(node_path=(), call_id="c", result_preview="", is_error=False),
        ThinkingEvent(node_path=(), text="t"),
        DelegationEvent(node_path=(), child_path=(0,), description="d"),
    ]
    assert len(events) == 6


def test_node_status_event_has_result_field():
    """Backwards-compat: original NodeEvent had a result field for done events."""
    ev = NodeStatusEvent(node_path=(), status="done", result="final summary")
    assert ev.result == "final summary"
    # Also verify alias works with result
    ev2 = NodeEvent(node_path=(), status="done", result="x")
    assert ev2.result == "x"
