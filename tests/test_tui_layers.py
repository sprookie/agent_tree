"""LogStore / SessionMetrics / 命令解析测试。"""
from __future__ import annotations

import pytest

from agent_tree.events import (
    DelegationEvent,
    NodeStatusEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent_tree.tui.commands import parse_command
from agent_tree.tui.logs import LogStore
from agent_tree.tui.metrics import (
    SessionMetrics,
    compact_number,
    estimate_tokens,
    format_clock,
)


def _store() -> LogStore:
    return LogStore(clock=lambda: "14:31:00")


# ── LogStore ────────────────────────────────────────────────────────────

def test_token_events_are_coalesced():
    store = _store()
    store.add_event(TokenEvent((), "Hello "))
    store.add_event(TokenEvent((), "world"))
    entries = store.all()
    assert len(entries) == 1
    assert entries[0].message == "Hello world"
    assert entries[0].stream == "token"
    assert entries[0].level == "note"


def test_thinking_is_separate_and_collapsed():
    store = _store()
    store.add_event(ThinkingEvent((), "secret"))
    store.add_event(TokenEvent((), "visible"))
    store.add_event(ThinkingEvent((), "second"))
    entries = store.all()
    assert [e.stream for e in entries] == ["thinking", "token", "thinking"]
    assert all(not e.expanded for e in entries if e.is_thinking)
    store.expand_last_thinking()
    assert store.all()[-1].expanded is True
    assert store.all()[0].expanded is False


def test_event_level_mapping():
    store = _store()
    store.add_event(ToolCallEvent((), "read_file", "a.py", "c1"))
    store.add_event(ToolResultEvent((), "c1", "ok", False))
    store.add_event(ToolResultEvent((), "c2", "boom", True))
    store.add_event(DelegationEvent((), (0, 1), "sub"))
    store.add_event(NodeStatusEvent((), "done", elapsed=2.0))
    store.add_event(NodeStatusEvent((), "error", error="nope"))
    store.add_event(NodeStatusEvent((), "running"))
    levels = [e.level for e in store.all()]
    assert levels == ["tool", "ok", "error", "exec", "ok", "error"]
    assert store.all()[0].message.startswith("→ read_file")
    assert store.all()[1].message.startswith("← ok")
    assert "delegate L2 (0, 1)" in store.all()[3].message
    assert store.all()[4].message == "done · 2.0s"
    # running 不产生日志行
    assert len(store.all()) == 6


def test_event_names():
    store = _store()
    store.add_event(ToolCallEvent((), "t", "", "c"))
    store.add_event(ToolResultEvent((), "c", "r", False))
    store.add_event(NodeStatusEvent((), "done", elapsed=1.0))
    names = [e.event_name() for e in store.all()]
    assert names == ["tool.call", "tool.result", "node.done"]


def test_entries_for_scope_and_filter():
    store = _store()
    store.add_event(TokenEvent((), "root text"))
    store.add_event(TokenEvent((0,), "child text"))
    store.add_event(ToolCallEvent((1,), "grep", "x", "c"))
    assert len(store.entries_for((), None)) == 1
    assert len(store.entries_for((), {(), (0,), (1,)})) == 3
    assert len(store.entries_for((0,), None)) == 1
    assert len(store.entries_for((), {(), (0,), (1,)}, "grep")) == 1
    assert len(store.entries_for((), {(), (0,), (1,)}, "GREP")) == 1  # 大小写不敏感


def test_ring_buffer_capacity():
    store = LogStore(capacity=3, clock=lambda: "14:31:00")
    for i in range(5):
        store.add_event(ToolCallEvent((), f"t{i}", "", "c"))
    assert [e.message for e in store.all()] == ["→ t2()", "→ t3()", "→ t4()"]


def test_coalescing_stops_after_eviction():
    store = LogStore(capacity=2, clock=lambda: "14:31:00")
    store.add_event(TokenEvent((), "a"))
    store.add_event(TokenEvent((), "b"))
    store.add_event(ToolCallEvent((), "t", "", "c"))
    store.add_event(TokenEvent((), "c"))
    # 旧 token 条目已被淘汰，不应继续合并
    assert len([e for e in store.all() if e.stream == "token"]) == 1


def test_recent_and_clear():
    store = _store()
    for i in range(4):
        store.add_event(ToolCallEvent((), f"t{i}", "", "c"))
    assert [e.message for e in store.recent(2)] == ["→ t3()", "→ t2()"]
    assert store.recent(0) == []
    store.clear()
    assert store.all() == []


# ── SessionMetrics ──────────────────────────────────────────────────────

def test_metrics_token_estimates():
    metrics = SessionMetrics(context_limit=1000)
    metrics.observe(TokenEvent((0,), "x" * 400))
    metrics.observe(ThinkingEvent((0,), "y" * 40))
    metrics.observe(ToolCallEvent((0,), "execute", "ls -la", "c"))
    metrics.observe(ToolResultEvent((0,), "c", "z" * 20, False))
    node = metrics.node((0,))
    assert node.output_tokens == 100 + 10
    assert node.input_tokens > 0
    assert node.tool_calls == 1
    assert metrics.context_used == node.total_tokens
    assert metrics.context_ratio == pytest.approx(metrics.context_used / 1000)


def test_metrics_cost_unknown_by_default():
    metrics = SessionMetrics()
    metrics.observe(TokenEvent((), "x" * 100))
    assert metrics.cost_known is False
    assert metrics.node(()).cost_usd == 0.0


def test_metrics_cost_with_prices():
    metrics = SessionMetrics(price_in=1.0, price_out=2.0)
    metrics.observe(TokenEvent((), "x" * 4000))  # 1000 out tokens
    assert metrics.cost_known is True
    assert metrics.node(()).cost_usd == pytest.approx(2.0)


def test_metrics_elapsed_from_status_event():
    metrics = SessionMetrics()
    metrics.observe(NodeStatusEvent((), "done", elapsed=3.5))
    assert metrics.node(()).elapsed == 3.5


def test_metrics_restart_and_env(monkeypatch):
    monkeypatch.setenv("AGENT_TREE_CONTEXT_LIMIT", "4096")
    monkeypatch.setenv("AGENT_TREE_PRICE_OUT", "0.5")
    metrics = SessionMetrics.from_env()
    assert metrics.context_limit == 4096
    assert metrics.price_out == 0.5
    metrics.observe(TokenEvent((), "x" * 40))
    metrics.restart()
    assert metrics.context_used == 0


def test_format_helpers():
    assert compact_number(999) == "999"
    assert compact_number(1000) == "1.0k"
    assert compact_number(62400) == "62.4k"
    assert format_clock(0) == "00:00"
    assert format_clock(1122) == "18:42"
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd" * 5) == 5


# ── 命令解析 ────────────────────────────────────────────────────────────

@pytest.mark.parametrize(
    "raw,expected",
    [
        ("/quit", "quit"),
        ("/q", "quit"),
        (":exit", "quit"),
        ("/pause", "pause"),
        ("/resume", "resume"),
        ("/continue", "resume"),
        ("/help", "help"),
        ("/?", "help"),
        ("/clear", "clear"),
        ("/filter", "clear-filter"),
        ("/nope", "unknown"),
        ("/attach", "unknown"),
        ("/focus sideways", "unknown"),
        ("/theme", "unknown"),
        ("", "unknown"),
    ],
)
def test_command_types(raw, expected):
    assert parse_command(raw).type == expected


def test_command_arguments():
    assert parse_command("/attach researcher").argument == "researcher"
    assert parse_command("/filter error tool").argument == "error tool"
    assert parse_command("/focus output").argument == "output"
    assert parse_command("/theme high-contrast").argument == "high-contrast"
    assert parse_command("/task write a report").argument == "write a report"


def test_bare_text_is_task():
    command = parse_command("  write a long report  ")
    assert command.type == "task"
    assert command.argument == "write a long report"
