from __future__ import annotations

import argparse
import asyncio
import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

# Search parent directories for .env (works regardless of install location)
load_dotenv(find_dotenv(usecwd=True), override=False)

from .events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from .tree_executor import TreeExecutor
from .tree_parser import TreeParser
from .tui.app import TreeApp
from .tui.themes import DEFAULT_THEME, available_themes


def main() -> None:
    _default_model = os.environ.get("AGENT_TREE_MODEL", "openai:deepseek-v4-pro")
    _default_leaf = os.environ.get("AGENT_TREE_LEAF_MODEL", "openai:deepseek-v4-flash")
    _default_depth = int(os.environ.get("AGENT_TREE_MAX_DEPTH", "3"))

    parser = argparse.ArgumentParser(
        prog="agent-tree",
        description="Multi-level tree-shaped sub-agent system",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
examples:
  agent-tree                                          # open TUI (plan preview before running)
  agent-tree "analyse Linux scheduler"               # CLI one-shot
  agent-tree --tree-file plan.txt "…"                # load tree from file
  agent-tree --dry-run --tree-file plan.txt          # print parsed plan only
  agent-tree --max-depth 2 "summarise XYZ"           # limit depth
  agent-tree --leaf-model openai:deepseek-v4-pro "…" # same model for all layers
  agent-tree --tui "any task"                        # force TUI
""",
    )
    parser.add_argument("task", nargs="?", help="Task (omit to open TUI)")
    parser.add_argument(
        "--model",
        default=_default_model,
        help=f"Root/orchestrator model (default: {_default_model})",
    )
    parser.add_argument(
        "--leaf-model",
        default=_default_leaf,
        dest="leaf_model",
        help=f"Leaf agent model (default: {_default_leaf})",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        default=_default_depth,
        dest="max_depth",
        help=f"Maximum recursion depth (default: {_default_depth})",
    )
    parser.add_argument("--tui", action="store_true", help="Force TUI mode")
    parser.add_argument(
        "--tree-file",
        dest="tree_file",
        help="Load the task tree from a file (@tree syntax or an indented list)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        dest="dry_run",
        help="Only parse and print the plan, then exit (no execution)",
    )
    parser.add_argument(
        "--theme",
        default=os.environ.get("AGENT_TREE_THEME", DEFAULT_THEME),
        help=f"TUI theme (default: {DEFAULT_THEME}; see --list-themes)",
    )
    parser.add_argument(
        "--list-themes",
        action="store_true",
        dest="list_themes",
        help="List available TUI themes and exit",
    )
    args = parser.parse_args()

    if args.list_themes:
        print("available themes:")
        for name in available_themes():
            marker = " (default)" if name == DEFAULT_THEME else ""
            print(f"  - {name}{marker}")
        return

    task_text = args.task
    if args.tree_file:
        path = Path(args.tree_file)
        if not path.is_file():
            parser.error(f"tree file not found: {path}")
        task_text = path.read_text(encoding="utf-8")

    if args.dry_run:
        if not task_text:
            parser.error("--dry-run requires a task argument or --tree-file")
        _print_plan(task_text)
        return

    if task_text and not args.tui:
        asyncio.run(_run_cli(task_text, args.model, args.leaf_model, args.max_depth))
    else:
        TreeApp(
            model=args.model,
            leaf_model=args.leaf_model,
            max_depth=args.max_depth,
            theme=args.theme,
        ).run()


def _print_plan(text: str) -> None:
    """打印解析后的计划树（不执行）。"""
    report = TreeParser().parse_report(text)
    source = {
        "explicit": "@tree marker",
        "list": "auto-detected list",
        "flat": "plain task (not decomposed)",
    }[report.source]
    print(f"[plan] source={source}  {report.summary()}")
    for warning in report.warnings:
        print(f"[plan] ! {warning}")
    print()
    print(TreeParser.outline(report.tree))


async def _run_cli(task: str, model: str, leaf_model: str, max_depth: int) -> None:
    print(f"[agent-tree] model={model}  leaf={leaf_model}  max_depth={max_depth}")

    report = TreeParser().parse_report(task)
    print(f"[agent-tree] plan: {report.summary()} (source={report.source})")
    for warning in report.warnings:
        print(f"[agent-tree] ! {warning}")
    print()
    print(TreeParser.outline(report.tree))
    print()

    tree = report.tree

    queue: asyncio.Queue[StreamEvent] = asyncio.Queue()
    executor = TreeExecutor(model, leaf_model=leaf_model, max_depth=max_depth, event_queue=queue)

    # Drain events concurrently while executor runs
    async def _drain() -> None:
        while True:
            event: StreamEvent = await queue.get()
            _print_event(event)

    drain_task = asyncio.create_task(_drain())
    try:
        result = await executor.execute(tree)
    finally:
        # Let drain flush remaining events before cancelling
        await asyncio.sleep(0.05)
        drain_task.cancel()
        try:
            await drain_task
        except asyncio.CancelledError:
            pass
        # Flush any stragglers
        while not queue.empty():
            _print_event(queue.get_nowait())

    print()
    print("═" * 65)
    print("  RESULT")
    print("═" * 65)
    print(result)


def _print_event(evt: StreamEvent) -> None:
    path = ".".join(str(i) for i in evt.node_path) or "root"
    if isinstance(evt, NodeStatusEvent):
        icon = {"running": "◷", "done": "✓", "error": "✗", "pending": "○"}[evt.status]
        desc = evt.description[:60]
        timing = f" ({evt.elapsed:.1f}s)" if evt.elapsed else ""
        err = f"  ← {evt.error}" if evt.error else ""
        print(f"  {icon} [{path}] {desc}{timing}{err}")
    elif isinstance(evt, TokenEvent):
        print(f"    tok[{path}]: {evt.text[:50]!r}", end="", flush=True)
    elif isinstance(evt, ToolCallEvent):
        print(f"    → [{path}] {evt.tool_name}({evt.args_preview[:40]})")
    elif isinstance(evt, ToolResultEvent):
        print(f"    ← [{path}] {evt.result_preview[:40]}")
    elif isinstance(evt, ThinkingEvent):
        print(f"    (thinking[{path}]: {evt.text[:40]}...)")
    elif isinstance(evt, DelegationEvent):
        print(f"    → [{path}] delegate to {evt.child_path}: {evt.description[:40]}")


if __name__ == "__main__":
    main()
