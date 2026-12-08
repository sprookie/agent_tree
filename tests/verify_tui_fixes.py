"""verify_tui_fixes.py — headless verification of the four executor fixes,
plus a Textual TUI screenshot proving the display reflects them.

Run:  PYTHONPATH=src python3 tests/verify_tui_fixes.py
(no real LLM / API keys needed — agents are faked).
"""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

# --- bootstrap src onto sys.path ---
_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "src"))

from langchain_core.messages import AIMessageChunk, ToolMessage  # noqa: E402

from agent_tree.events import (  # noqa: E402
    DelegationEvent,
    NodeStatusEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent_tree.tree_executor import TreeExecutor  # noqa: E402
from agent_tree.tree_node import TreeNode  # noqa: E402
import agent_tree.tree_executor as te_mod  # noqa: E402

results: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))


class FakeAgent:
    """Fake compiled graph: astream yields a list of (msg, metadata) chunks."""

    def __init__(self, chunks):
        self._chunks = chunks

    async def astream(self, inp, stream_mode="messages"):
        for chunk in self._chunks:
            if isinstance(chunk, BaseException):
                raise chunk
            yield (chunk, {"langgraph_node": "model"})


class ListQueue:
    """Minimal stand-in for asyncio.Queue capturing events."""

    def __init__(self):
        self.items: list = []

    def put_nowait(self, ev):
        self.items.append(ev)


# ---------------------------------------------------------------------------
# Part A — logic assertions for each fix
# ---------------------------------------------------------------------------

async def part_a():
    print("\n=== Part A: logic assertions ===")

    # --- Fix 1: _summarize attributes tokens to the real node_path ---
    # tree: root -> mid(0,) -> leaf(0,0); mid's summary must emit to (0,) not ()
    tree = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="mid", node_path=(0,), children=[
            TreeNode(description="leaf", node_path=(0,0)),
        ]),
    ])
    q = ListQueue()
    ex = TreeExecutor("anthropic:claude-haiku", leaf_model="anthropic:claude-haiku",
                      max_depth=2, event_queue=q)

    def fake_create(*a, **k):
        # leaf streams its output; summarize streams "synthesis"
        return FakeAgent([AIMessageChunk(content="synthesis")])

    orig = te_mod.create_tree_agent
    te_mod.create_tree_agent = fake_create
    try:
        await ex.execute(tree)
    finally:
        te_mod.create_tree_agent = orig

    mid_tokens = [e for e in q.items
                  if isinstance(e, TokenEvent) and e.node_path == (0,)]
    root_syn = [e for e in q.items
                if isinstance(e, TokenEvent) and e.node_path == ()
                and e.text == "synthesis"]
    # Pre-fix _summarize hardcoded node_path=() so BOTH mid and root synthesis
    # landed at root (root_syn == 2, mid_tokens == 0). Post-fix each layer's
    # synthesis is attributed to its own path: exactly 1 at (0,) and 1 at ().
    check("fix1: mid-layer summary attributed to (0,)",
          len(mid_tokens) == 1 and mid_tokens[0].text == "synthesis",
          f"{len(mid_tokens)} token-event(s) at (0,)")
    check("fix1: NOT duplicated at root () (root has only its own)",
          len(root_syn) == 1,
          f"root 'synthesis' token-events: {len(root_syn)}")

    # --- Fix 2: ToolResultEvent.is_error reflects ToolMessage.status ---
    q2 = ListQueue()
    ex2 = TreeExecutor("openai:m", max_depth=1, event_queue=q2)
    err_msg = ToolMessage(content="boom", tool_call_id="c1", status="error")
    ok_msg = ToolMessage(content="ok", tool_call_id="c2", status="success")
    ex2._dispatch_chunk((0,), err_msg, {})
    ex2._dispatch_chunk((0,), ok_msg, {})
    tr = {e.call_id: e for e in q2.items if isinstance(e, ToolResultEvent)}
    check("fix2: error tool result flagged is_error=True",
          tr["c1"].is_error is True, f"status was 'error'")
    check("fix2: success tool result flagged is_error=False",
          tr["c2"].is_error is False, f"status was 'success'")

    # --- Fix 3: partial failure tolerance ---
    tree3 = TreeNode(description="root", node_path=(), children=[
        TreeNode(description="child A", node_path=(0,)),
        TreeNode(description="child B", node_path=(1,)),
    ])
    q3 = ListQueue()
    ex3 = TreeExecutor("openai:m", max_depth=1, event_queue=q3)

    async def fake_leaf(node, remaining_depth):
        if node.node_path == (1,):
            raise RuntimeError("B failed")
        return "A ok"

    async def fake_sum(task, results, node_path=()):
        return "SUMMARY: " + " | ".join(results)

    ex3._run_leaf = fake_leaf
    ex3._summarize = fake_sum
    try:
        out = await ex3.execute(tree3)
        raised = False
    except Exception as e:
        out, raised = str(e), True
    check("fix3: one failing sibling does NOT abort the tree",
          not raised, f"result={out!r}")
    check("fix3: failed child appears in summary",
          not raised and "[failed: B failed]" in out)
    check("fix3: successful sibling's result preserved",
          not raised and "A ok" in out)

    # --- Fix 4: delegation child_path increments per task call ---
    q4 = ListQueue()
    ex4 = TreeExecutor("openai:m", max_depth=2, event_queue=q4)
    chunks = [
        AIMessageChunk(content="", tool_calls=[
            {"name": "task", "args": {"description": "first"}, "id": "1"}]),
        AIMessageChunk(content="", tool_calls=[
            {"name": "task", "args": {"description": "second"}, "id": "2"}]),
    ]
    ctx: dict = {}
    for c in chunks:
        ex4._dispatch_chunk((0,), c, ctx)
    delegs = [e for e in q4.items if isinstance(e, DelegationEvent)]
    paths = [d.child_path for d in delegs]
    check("fix4: two delegations get distinct increasing child paths",
          paths == [(0, 0), (0, 1)], f"child_paths={paths}")
    check("fix4: delegation descriptions preserved",
          [d.description for d in delegs] == ["first", "second"])


# ---------------------------------------------------------------------------
# Part B — headless TUI run + SVG screenshot
# ---------------------------------------------------------------------------

async def part_b():
    print("\n=== Part B: TUI headless run + screenshot ===")
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from textual.widgets import Markdown

    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    out_dir = _ROOT / "tests" / "_out"
    out_dir.mkdir(exist_ok=True)
    svg_path = out_dir / "tui_screenshot.svg"

    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = app._router
        adapter = app._adapter

        tv.init_tree("Demo: tree-shaped analysis")

        evs = [
            NodeStatusEvent(node_path=(), status="running",
                            description="Demo: tree-shaped analysis"),
            NodeStatusEvent(node_path=(0,), status="running",
                            description="Analyse core module"),
            TokenEvent(node_path=(0,), text="Examining the scheduler internals...\n"),
            ThinkingEvent(node_path=(0,), text="Considering CFS vs realtime paths.\n"),
            NodeStatusEvent(node_path=(0, 0), status="running",
                            description="Key data structures"),
            NodeStatusEvent(node_path=(0, 0), status="done",
                            description="Key data structures", elapsed=1.2),
            ToolCallEvent(node_path=(0,), tool_name="read_file",
                          args_preview="src/core.py", call_id="c1"),
            ToolResultEvent(node_path=(0,), call_id="c1",
                            result_preview="200 lines read", is_error=False),
            ToolCallEvent(node_path=(0,), tool_name="execute",
                          args_preview="bad-cmd --fail", call_id="c2"),
            ToolResultEvent(node_path=(0,), call_id="c2",
                            result_preview="command not found", is_error=True),
            DelegationEvent(node_path=(0,), child_path=(0, 0),
                            description="delegate: data structures"),
            DelegationEvent(node_path=(0,), child_path=(0, 1),
                            description="delegate: entry functions"),
            NodeStatusEvent(node_path=(0, 1), status="running",
                            description="Scheduling entry functions"),
            NodeStatusEvent(node_path=(0, 1), status="done",
                            description="Scheduling entry functions", elapsed=2.1),
            NodeStatusEvent(node_path=(1,), status="running",
                            description="Analyse I/O layer"),
            NodeStatusEvent(node_path=(1,), status="error",
                            description="Analyse I/O layer",
                            error="connection refused", elapsed=0.8),
            NodeStatusEvent(node_path=(0,), status="done",
                            description="Analyse core module", elapsed=3.5),
            NodeStatusEvent(node_path=(), status="done",
                            description="Demo: tree-shaped analysis",
                            result="Final synthesis", elapsed=4.0),
        ]
        for ev in evs:
            router.publish(ev)
            await pilot.pause(0.02)

        # Pin focus on (0,) and replay its history so the focus stream shows
        # the token/thinking/tool-error/delegation content.
        adapter.set_focus((0,))
        await pilot.pause(0.1)

        app.query_one("#report-content", Markdown).update(
            "## Final report\n\nSynthesised from 2 sub-tasks "
            "(1 success, 1 error). Tool error and delegations visible above."
        )
        await pilot.pause(0.1)

        tree_text = str(tv._render_to_text())
        focus_text = fs.get_text()

        try:
            svg = app.export_screenshot()
            svg_path.write_text(svg, encoding="utf-8")
            print(f"  screenshot saved -> {svg_path} ({svg_path.stat().st_size} bytes)")
        except Exception as e:
            print(f"  (export_screenshot unavailable: {e})")

        await pilot.press("ctrl+q")

    # Display assertions
    check("tui: tree shows error node (1,)",
          "connection refused" in tree_text)
    check("tui: tree shows done node with timing",
          "1.2s" in tree_text or "[1.2s]" in tree_text)
    check("tui: focus stream shows tool error (red)",
          "command not found" in focus_text)
    check("tui: focus stream shows delegation labels",
          "delegate: data structures" in focus_text
          and "delegate: entry functions" in focus_text)
    check("tui: focus stream shows streamed token text",
          "scheduler internals" in focus_text)

    print("\n--- rendered TreeView (plain text) ---")
    print(tree_text.rstrip("\n"))
    print("\n--- FocusStream for node (0,) ---")
    print(focus_text.rstrip("\n"))


async def main():
    await part_a()
    await part_b()
    print("\n=== summary ===")
    npass = sum(1 for _, ok, _ in results if ok)
    nfail = len(results) - npass
    for name, ok, detail in results:
        if not ok:
            print(f"  FAILED: {name} — {detail}")
    print(f"\n{npass}/{len(results)} checks passed, {nfail} failed")
    sys.exit(1 if nfail else 0)


if __name__ == "__main__":
    asyncio.run(main())
