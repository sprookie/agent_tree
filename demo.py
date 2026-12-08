"""Demo script: run a tree agent with streaming event observability."""

from __future__ import annotations

import asyncio
import os

from dotenv import find_dotenv, load_dotenv

load_dotenv(find_dotenv(usecwd=True), override=False)

from agent_tree import TreeExecutor, TreeParser
from agent_tree.events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent_tree.tui.router import EventRouter


SAMPLE_TASK = """@tree
Analyse the Python asyncio event loop implementation
  - Analyse the core event loop
      - Event loop base class design
      - Task scheduling mechanism
  - Analyse I/O handling
      - Selector event loop
      - Transport and protocol abstractions
  - Analyse coroutine integration
      - How coroutines are scheduled
      - Cancellation mechanism
"""

MODEL = os.environ.get("AGENT_TREE_MODEL", "openai:deepseek-v4-pro")
MAX_DEPTH = int(os.environ.get("AGENT_TREE_MAX_DEPTH", "3"))


def _format_event(ev: StreamEvent) -> str | None:
    path = ".".join(str(i) for i in ev.node_path) or "root"
    if isinstance(ev, NodeStatusEvent):
        icon = {"running": "◷", "done": "✓", "error": "✗", "pending": "○"}[ev.status]
        elapsed = f" ({ev.elapsed:.1f}s)" if ev.elapsed else ""
        return f"  {icon} [{path}] {ev.description[:60]}{elapsed}"
    if isinstance(ev, TokenEvent):
        return f"    tok[{path}]: {ev.text[:50]!r}"
    if isinstance(ev, ToolCallEvent):
        return f"    → [{path}] {ev.tool_name}({ev.args_preview[:40]})"
    if isinstance(ev, ToolResultEvent):
        return f"    ← [{path}] {ev.result_preview[:40]}"
    if isinstance(ev, ThinkingEvent):
        return f"    (thinking[{path}]: {ev.text[:40]}...)"
    if isinstance(ev, DelegationEvent):
        return f"    → [{path}] delegate to {ev.child_path}: {ev.description[:40]}"
    return None


async def main():
    print(f"model: {MODEL}  max_depth: {MAX_DEPTH}")
    print()

    parser = TreeParser()
    tree = parser.parse(SAMPLE_TASK)

    router = EventRouter()
    router.add_listener(lambda ev: (lambda s: print(s) if s else None)(_format_event(ev)))

    executor = TreeExecutor(MODEL, max_depth=MAX_DEPTH, event_queue=router)
    result = await executor.execute(tree)

    print()
    print("=" * 70)
    print("FINAL REPORT")
    print("=" * 70)
    print(result)


if __name__ == "__main__":
    asyncio.run(main())
