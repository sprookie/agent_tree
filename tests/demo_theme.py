"""Forest 主题视觉验证：无头驱动 TreeApp 发布合成事件并导出 SVG 截图。

运行：
    PYTHONPATH=src python3 tests/demo_theme.py
输出：
    tests/_out/theme_forest.svg
"""
import asyncio
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "src"))

from agent_tree.events import (
    DelegationEvent,
    NodeStatusEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from agent_tree.tui.app import TreeApp
from agent_tree.tui.widgets import TreeView, FocusStreamView


async def main() -> None:
    out_dir = _ROOT / "tests" / "_out"
    out_dir.mkdir(parents=True, exist_ok=True)

    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, theme="forest")
    async with app.run_test(headless=True, size=(130, 44)) as pilot:
        assert app.theme == "forest", f"theme not applied: {app.theme}"
        print(f"[OK] theme applied: {app.theme}")

        # ── 1) splash 屏截图 ──
        await pilot.pause(0.5)  # 等 splash 挂载 + 闪烁一帧
        svg_splash = app.export_screenshot()
        splash_out = out_dir / "theme_forest_splash.svg"
        splash_out.write_text(svg_splash, encoding="utf-8")
        print(f"[OK] splash screenshot -> {splash_out.name} ({splash_out.stat().st_size} bytes)")
        for hex_color, what in [
            ("#86efac", "logo-light"),
            ("#4ade80", "logo-main"),
            ("#166534", "logo-trunk"),
        ]:
            found = hex_color.lower() in svg_splash.lower()
            print(f"[{'OK' if found else 'FAIL'}] splash {what} {hex_color}: {found}")

        # dismiss splash → 主界面
        await pilot.press("space")
        await pilot.pause(0.2)

        # ── 2) 主界面截图 ──
        tv = app.query_one(TreeView)
        tv.init_tree("Analyse agent_tree TUI theme system")
        r = app._router

        # root running → 两个 L1 子节点
        r.publish(NodeStatusEvent(node_path=(), status="running",
                                  description="Analyse agent_tree TUI theme system"))
        r.publish(NodeStatusEvent(node_path=(0,), status="done",
                                  description="Theme registry & palette", elapsed=1.8))
        r.publish(NodeStatusEvent(node_path=(1,), status="running",
                                  description="Refactor widgets to palette"))

        # 焦点在 (1,)：流式 token + 思考 + 工具调用 + 派发
        r.publish(TokenEvent(node_path=(1,), text="Refactoring widget renderers to consume the theme palette... "))
        r.publish(ThinkingEvent(node_path=(1,), text="map each hardcoded color\nto a semantic role\n"))
        r.publish(ToolCallEvent(node_path=(1,), tool_name="read_file",
                                args_preview="tree_view.py", call_id="c1"))
        r.publish(ToolResultEvent(node_path=(1,), call_id="c1",
                                  result_preview="233 lines loaded", is_error=False))
        r.publish(ToolCallEvent(node_path=(1,), tool_name="write_file",
                                args_preview="forest.py", call_id="c2"))
        r.publish(ToolResultEvent(node_path=(1,), call_id="c2",
                                  result_preview="permission denied", is_error=True))
        r.publish(DelegationEvent(node_path=(1,), child_path=(1, 0),
                                  description="Sweep remaining bare colors"))

        # L2 孙子节点
        r.publish(NodeStatusEvent(node_path=(1, 0), status="done",
                                  description="Sweep remaining bare colors", elapsed=0.9))
        r.publish(NodeStatusEvent(node_path=(1, 1), status="error",
                                  description="Hot-reload palette", elapsed=0.4,
                                  error="css parse failed"))
        r.publish(NodeStatusEvent(node_path=(1, 2), status="pending",
                                  description="Screenshot verification"))

        # 焦点树指针指向 running 的 (1,)
        tv.set_focus_pointer((1,))

        # 报告面板
        app.query_one("#report-content").update(
            "## Theme refactor progress\n\n"
            "- `themes/` registry: **done**\n"
            "- widgets palette sweep: **running**\n"
            "- screenshot check: pending\n"
        )

        await pilot.pause(0.35)  # 让 spinner 转几帧
        svg = app.export_screenshot()
        out = out_dir / "theme_forest.svg"
        out.write_text(svg, encoding="utf-8")
        print(f"[OK] screenshot -> {out} ({out.stat().st_size} bytes)")

        # 颜色抽查：SVG 里应出现 forest 主绿与背景色
        for hex_color, what in [
            ("#4ade80", "primary green"),
            ("#2dd4bf", "secondary teal"),
            ("#10141a", "background"),
            ("#a3e635", "accent lime"),
        ]:
            found = hex_color.lower() in svg.lower()
            print(f"[{'OK' if found else 'FAIL'}] {what} {hex_color} in svg: {found}")

        # ── 3) 计划预览截图（P0：提交 → 预览 → 确认） ──
        from textual.widgets import TextArea

        app.query_one("#task-textarea", TextArea).load_text(
            "@tree\nRefactor TUI to plan-preview flow\n"
            "  - Parser report & warnings\n"
            "  - Plan preview before execute\n"
            "      - Enter to run\n"
            "      - Esc to edit\n"
            "  - AI decomposition\n"
        )
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.3)
        svg_plan = app.export_screenshot()
        plan_out = out_dir / "theme_forest_plan.svg"
        plan_out.write_text(svg_plan, encoding="utf-8")
        print(f"[OK] plan screenshot -> {plan_out.name} ({plan_out.stat().st_size} bytes)")

        plan_text = _svg_text(svg_plan)
        for probe in ["PLAN", "计划预览", "Enter", "○", "节点"]:
            found = probe in plan_text
            print(f"[{'OK' if found else 'FAIL'}] plan preview contains {probe!r}: {found}")

        await pilot.press("ctrl+q")


def _svg_text(svg: str) -> str:
    """拼接 SVG 中的 <text> 内容，便于断言实际渲染出的字符。"""
    import re

    return "".join(re.findall(r">([^<]*)</text>", svg))


if __name__ == "__main__":
    asyncio.run(main())
