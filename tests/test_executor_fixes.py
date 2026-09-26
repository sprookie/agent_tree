"""Unit tests for the four executor fixes plus edge cases.

These complement the existing test_tree_executor*.py files by focusing on
the new behaviour introduced by the bug-fix pass:

1. _summarize attributes streamed tokens to the real node_path (not root)
2. ToolResultEvent.is_error reflects ToolMessage.status
3. _gather_children tolerates partial sibling failures
4. DelegationEvent.child_path increments per task call within a stream
"""
from __future__ import annotations

import asyncio

import pytest

from langchain_core.messages import AIMessageChunk, ToolMessage

from agent_tree.events import (
    DelegationEvent,
    TokenEvent,
    ToolResultEvent,
)
from agent_tree.tree_executor import TreeExecutor
from agent_tree.tree_node import TreeNode
import agent_tree.tree_executor as te_mod


class FakeAgent:
    """Fake compiled graph: astream yields scripted (msg, metadata) chunks."""

    def __init__(self, chunks):
        self._chunks = chunks

    async def astream(self, inp, stream_mode="messages"):
        for chunk in self._chunks:
            if isinstance(chunk, BaseException):
                raise chunk
            yield (chunk, {"langgraph_node": "model"})


class ListQueue:
    def __init__(self):
        self.items: list = []

    def put_nowait(self, ev):
        self.items.append(ev)


def _mk_ai(content="", tool_calls=None, additional_kwargs=None):
    return AIMessageChunk(
        content=content,
        tool_calls=tool_calls or [],
        additional_kwargs=additional_kwargs or {},
    )


# ---------------------------------------------------------------------------
# Fix 1 — _summarize node_path attribution
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_summarize_attributes_tokens_to_real_node_path():
    # root -> mid(0,) -> leaf(0,0); mid's synthesis must stream to (0,)
    tree = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="mid", node_path=(0,), children=[
            TreeNode(description="leaf", node_path=(0, 0)),
        ]),
    ])
    q = ListQueue()
    ex = TreeExecutor("anthropic:claude", leaf_model="anthropic:claude",
                      max_depth=2, event_queue=q)

    orig = te_mod.create_tree_agent
    te_mod.create_tree_agent = lambda *a, **k: FakeAgent([_mk_ai("synthesis")])
    try:
        await ex.execute(tree)
    finally:
        te_mod.create_tree_agent = orig

    mid_tokens = [e for e in q.items
                  if isinstance(e, TokenEvent) and e.node_path == (0,)]
    root_syn = [e for e in q.items
                if isinstance(e, TokenEvent) and e.node_path == ()
                and e.text == "synthesis"]
    assert len(mid_tokens) == 1
    # Pre-fix both mid+root synthesis landed at root (==2); now exactly 1 each.
    assert len(root_syn) == 1


# ---------------------------------------------------------------------------
# Fix 2 — ToolResultEvent.is_error
# ---------------------------------------------------------------------------

def test_tool_result_error_status_detected():
    ex = TreeExecutor("openai:m", max_depth=1)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    ex._dispatch_chunk((0,), ToolMessage(content="boom", tool_call_id="c1",
                                         status="error"), {})
    tr = next(e for e in q.items if isinstance(e, ToolResultEvent))
    assert tr.is_error is True


def test_tool_result_success_status_detected():
    ex = TreeExecutor("openai:m", max_depth=1)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    ex._dispatch_chunk((0,), ToolMessage(content="ok", tool_call_id="c2",
                                         status="success"), {})
    tr = next(e for e in q.items if isinstance(e, ToolResultEvent))
    assert tr.is_error is False


def test_tool_result_missing_status_defaults_to_success():
    """If a ToolMessage has no status attr we must not crash; default = success."""
    ex = TreeExecutor("openai:m", max_depth=1)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    bare = ToolMessage(content="x", tool_call_id="c3")  # status defaults "success"
    ex._dispatch_chunk((0,), bare, {})
    tr = next(e for e in q.items if isinstance(e, ToolResultEvent))
    assert tr.is_error is False


# ---------------------------------------------------------------------------
# Fix 3 — partial failure tolerance
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_partial_failure_does_not_abort_tree():
    tree = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,)),
    ])
    q = ListQueue()
    ex = TreeExecutor("openai:m", max_depth=1, event_queue=q)

    async def fake_leaf(node, remaining_depth):
        if node.node_path == (1,):
            raise RuntimeError("B failed")
        return "A ok"

    async def fake_sum(task, results, node_path=()):
        return "SUMMARY: " + " | ".join(results)

    ex._run_leaf = fake_leaf
    ex._summarize = fake_sum

    out = await ex.execute(tree)
    assert "A ok" in out
    assert "[failed: B failed]" in out


@pytest.mark.asyncio
async def test_all_children_fail_raises():
    tree = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,)),
    ])
    q = ListQueue()
    ex = TreeExecutor("openai:m", max_depth=1, event_queue=q)

    async def fail_leaf(node, remaining_depth):
        raise RuntimeError(f"{node.description} down")

    ex._run_leaf = fail_leaf
    with pytest.raises(RuntimeError, match="all 2 child tasks failed"):
        await ex.execute(tree)


@pytest.mark.asyncio
async def test_failed_child_emits_error_status_event():
    tree = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="A", node_path=(0,)),
        TreeNode(description="B", node_path=(1,)),
    ])
    q = ListQueue()
    ex = TreeExecutor("openai:m", max_depth=1, event_queue=q)

    async def fake_leaf(node, remaining_depth):
        if node.node_path == (1,):
            raise RuntimeError("B failed")
        return "A ok"

    async def fake_sum(task, results, node_path=()):
        return "ok"

    ex._run_leaf = fake_leaf
    ex._summarize = fake_sum
    await ex.execute(tree)

    err = [e for e in q.items
           if e.node_path == (1,) and e.status == "error"]
    assert len(err) == 1
    assert "B failed" in err[0].error


# ---------------------------------------------------------------------------
# Fix 4 — DelegationEvent child_path counter
# ---------------------------------------------------------------------------

def test_delegation_child_paths_increment():
    ex = TreeExecutor("openai:m", max_depth=2)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    chunks = [
        _mk_ai(tool_calls=[{"name": "task", "args": {"description": "first"}, "id": "1"}]),
        _mk_ai(tool_calls=[{"name": "task", "args": {"description": "second"}, "id": "2"}]),
        _mk_ai(tool_calls=[{"name": "task", "args": {"description": "third"}, "id": "3"}]),
    ]
    ctx: dict = {}
    for c in chunks:
        ex._dispatch_chunk((0,), c, ctx)
    delegs = [e for e in q.items if isinstance(e, DelegationEvent)]
    assert [d.child_path for d in delegs] == [(0, 0), (0, 1), (0, 2)]
    assert [d.description for d in delegs] == ["first", "second", "third"]


def test_delegation_counter_resets_per_stream():
    """A fresh ctx (new agent stream) must restart the counter at 0."""
    ex = TreeExecutor("openai:m", max_depth=2)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    chunk = _mk_ai(tool_calls=[{"name": "task", "args": {"description": "d"}, "id": "x"}])
    ex._dispatch_chunk((5,), chunk, {})  # fresh ctx
    ex._dispatch_chunk((5,), chunk, {})  # another fresh ctx
    delegs = [e for e in q.items if isinstance(e, DelegationEvent)]
    # Both start at seq 0 relative to their own stream
    assert [d.child_path for d in delegs] == [(5, 0), (5, 0)]


def test_non_task_tool_call_does_not_advance_delegation_counter():
    ex = TreeExecutor("openai:m", max_depth=2)
    q = ListQueue()
    ex._emit = lambda ev: q.items.append(ev)  # type: ignore
    ctx: dict = {}
    ex._dispatch_chunk((0,), _mk_ai(tool_calls=[
        {"name": "read_file", "args": {"path": "x"}, "id": "r"}]), ctx)
    ex._dispatch_chunk((0,), _mk_ai(tool_calls=[
        {"name": "task", "args": {"description": "d"}, "id": "t"}]), ctx)
    delegs = [e for e in q.items if isinstance(e, DelegationEvent)]
    assert len(delegs) == 1
    # counter unaffected by the intervening read_file call
    assert delegs[0].child_path == (0, 0)
