"""磷光主题视觉验证：无头驱动 TreeApp 发布合成事件并导出 SVG 截图。

运行：
    PYTHONPATH=src python3 tests/demo_theme.py
输出（tests/_out/）：
    phosphor_boot.svg   启动屏（像素树 + 启动终端）
    phosphor_main.svg   三栏运行态（AGENT TREE / OUTPUT / NODE INSPECTOR）
    phosphor_logs.svg   logs 标签页（整棵树日志）
    phosphor_plan.svg   计划预览（全 pending 树 + PLAN 提示条）
"""

from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "src"))

from agent_tree.events import (  # noqa: E402
    DelegationEvent,
    NodeStatusEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent_tree.tui.app import TreeApp  # noqa: E402
from agent_tree.tui.widgets import TreeView  # noqa: E402

OUT = _ROOT / "tests" / "_out"


def _svg_text(svg: str) -> str:
    return "".join(re.findall(r">([^<]*)</text>", svg))


def _shot(app, name: str) -> str:
    svg = app.export_screenshot()
    path = OUT / name
    path.write_text(svg, encoding="utf-8")
    print(f"[OK] {name} ({path.stat().st_size} bytes)")
    return svg


def _check(svg: str, probes: list[str], label: str) -> None:
    text = _svg_text(svg)
    for probe in probes:
        ok = probe in text
        print(f"[{'OK' if ok else 'FAIL'}] {label}: {probe!r}")


async def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, theme="phosphor")
    async with app.run_test(headless=True, size=(160, 48)) as pilot:
        assert app.theme == "phosphor", f"theme not applied: {app.theme}"
        print(f"[OK] theme applied: {app.theme}")

        # ── 1) 启动屏 ──
        await pilot.pause(0.5)
        svg = _shot(app, "phosphor_boot.svg")
        _check(svg, ["AGENT", "TREE", "TERMINAL", "Press", "ENTER"], "boot")
        for hex_color, what in [
            ("#b7f7bf", "bright"),
            ("#53d769", "primary"),
            ("#050807", "background"),
        ]:
            print(f"[{'OK' if hex_color in svg.lower() else 'FAIL'}] boot {what} {hex_color}")

        await pilot.press("enter")
        await pilot.pause(0.2)

        # ── 2) 三栏运行态 ──
        tv = app.query_one(TreeView)
        tv.init_tree("orchestrator")
        router = app._router
        events = [
            NodeStatusEvent((), "running", "orchestrator"),
            NodeStatusEvent((0,), "done", "planner", elapsed=131),
            NodeStatusEvent((0, 0), "done", "task.decompose", elapsed=12),
            NodeStatusEvent((1,), "running", "researcher", elapsed=516),
            NodeStatusEvent((1, 0), "done", "web.search", elapsed=14),
            NodeStatusEvent((1, 1), "running", "extract.sources"),
            NodeStatusEvent((2,), "pending", "builder"),
            NodeStatusEvent((2, 0), "pending", "implementation"),
            NodeStatusEvent((3,), "pending", "reviewer"),
            NodeStatusEvent((3, 0), "pending", "test.verify"),
            ThinkingEvent((1,), "split query into product + architecture + failure policy"),
            ToolCallEvent((1,), "web.search", '"ai agent harness execution tree"', "c1"),
            ToolResultEvent((1,), "c1", "14 results · filtered 6 duplicates", False),
            ToolCallEvent((1,), "extract.sources", "--depth=2 --cite", "c2"),
            ToolResultEvent((1,), "c2", "42 documents queued · 08 resolved", False),
            TokenEvent((1,), "merging overlapping claims by primary source"),
            DelegationEvent((1,), (1, 2), "synthesize.findings"),
        ]
        for event in events:
            router.publish(event)
            await pilot.pause(0.02)

        app._ui.selected = (1,)
        tv.redraw()
        await pilot.pause(0.35)
        svg = _shot(app, "phosphor_main.svg")
        _check(
            svg,
            ["agent-tree", "SESSION", "ACTIVE", "INSPECTOR", "TASK", "FOLLOW", "EVENT", "CONTEXT"],
            "main",
        )
        for hex_color, what in [
            ("#53d769", "primary"),
            ("#050807", "background"),
            ("#102417", "selected"),
            ("#1d4b2d", "border"),
        ]:
            print(f"[{'OK' if hex_color in svg.lower() else 'FAIL'}] main {what} {hex_color}")

        # ── 3) logs 标签页 ──
        await pilot.press("2")
        await pilot.pause(0.2)
        svg = _shot(app, "phosphor_logs.svg")
        _check(svg, ["FOLLOW", "SESSION"], "logs")
        await pilot.press("1")
        await pilot.pause(0.1)

        # ── 4) 计划预览 ──
        from textual.widgets import TextArea

        app.query_one("#task-textarea", TextArea).load_text(
            "@tree\nRefactor TUI to the phosphor layout\n"
            "  - Parser report & warnings\n"
            "  - Plan preview before execute\n"
            "      - Enter to run\n"
            "      - Esc to edit\n"
            "  - AI decomposition\n"
        )
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.3)
        svg = _shot(app, "phosphor_plan.svg")
        _check(svg, ["PLAN", "Enter", "Esc", "○", "⚠"], "plan")

        await pilot.press("ctrl+q")


if __name__ == "__main__":
    asyncio.run(main())
