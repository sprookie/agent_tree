"""P0 计划预览流程测试：提交 → 预览 → 确认执行 / 返回编辑 / AI 拆解。

这些测试保证「提交不再立即执行」这一交互契约。
"""
from __future__ import annotations

import pytest
from textual.widgets import Static, TextArea

from agent_tree import TreeParser
from agent_tree.tree_executor import TreeExecutor
from agent_tree.tree_planner import TreePlanner
from agent_tree.tui.app import TreeApp
from agent_tree.tui.widgets import TaskInput, TreeView


def _load(app, pilot_text: str):
    ta = app.query_one("#task-textarea", TextArea)
    ta.load_text(pilot_text)
    return ta


@pytest.mark.asyncio
async def test_submit_enters_plan_preview_without_executing():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "@tree\nroot\n  - a\n    - a1\n")
        await pilot.pause(0.1)

        app.action_submit_task()
        await pilot.pause(0.1)

        tv = app.query_one(TreeView)
        assert app._plan_mode is True
        assert app._executor_task is None, "预览阶段不应启动执行"
        # 完整计划已一次性载入，且全部为 pending
        assert tv.stats()[0] == 3
        assert all(n.status == "pending" for n in tv._node_states.values())
        # banner 与报告面板给出计划信息
        banner = str(app.query_one("#plan-banner", Static).content)
        assert "PLAN" in banner and "3 nodes" in banner
        assert app._plan_report is not None and app._plan_report.source == "explicit"

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_escape_returns_to_editing_and_keeps_text():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "@tree\nroot\n  - a\n")
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.1)
        assert app._plan_mode is True

        await pilot.press("escape")
        await pilot.pause(0.1)

        assert app._plan_mode is False
        assert app._plan_report is None
        assert app.query_one(TaskInput).get_text().strip().startswith("@tree")
        assert app.query_one(TreeView)._root is None  # 预览已撤下
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_enter_confirms_plan_and_runs(monkeypatch):
    ran: dict = {}

    async def fake_execute(self, tree):
        ran["tree"] = tree
        return "FAKE RESULT"

    monkeypatch.setattr(TreeExecutor, "execute", fake_execute)

    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "@tree\nroot\n  - a\n  - b\n")
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.1)

        await pilot.press("enter")
        await pilot.pause(0.3)

        assert app._plan_mode is False
        assert ran.get("tree") is not None
        assert len(ran["tree"].children) == 2
        assert app.query_one(TaskInput).get_text().strip() == ""  # 执行后清空输入
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_plain_text_plan_is_flat_and_offers_ai_split():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "write a long report about compilers")
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.1)

        assert app._plan_report is not None and app._plan_report.is_flat
        banner = str(app.query_one("#plan-banner", Static).content)
        assert "AI" in banner and "split" in banner
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_d_key_decomposes_flat_plan(monkeypatch):
    async def fake_decompose(self, task):
        return TreeParser().parse_report("@tree\nbig task\n  - part 1\n  - part 2\n  - part 3\n")

    monkeypatch.setattr(TreePlanner, "decompose", fake_decompose)

    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "huge vague task")
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.1)
        assert app._plan_report.is_flat

        await pilot.press("d")
        await pilot.pause(0.2)

        assert app._plan_report is not None
        assert app._plan_report.node_count == 4
        assert app.query_one(TreeView).stats()[0] == 4
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_input_status_line_reports_parse(monkeypatch):
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        ti = app.query_one(TaskInput)
        _load(app, "@tree\nroot\n  - a\n    - a1\n")
        await pilot.pause(0.1)
        summary = ti.parse_summary()
        assert "3 levels" in summary and "3 nodes" in summary
        assert "preview plan" in summary

        _load(app, "@tree\nroot\n  - a\n   - b\n")
        await pilot.pause(0.1)
        assert "⚠" in ti.parse_summary()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_ctrl_l_clears_plan_mode():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        _load(app, "@tree\nroot\n  - a\n")
        await pilot.pause(0.1)
        app.action_submit_task()
        await pilot.pause(0.1)
        assert app._plan_mode is True

        await pilot.press("ctrl+l")
        await pilot.pause(0.1)
        assert app._plan_mode is False
        assert app.query_one(TreeView)._root is None
        await pilot.press("ctrl+q")
