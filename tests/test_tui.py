import asyncio
import pytest

from agent_tree.tui.app import TreeApp
from agent_tree.tui.widgets import TreeView, TaskInput
from textual.widgets import Markdown


@pytest.mark.asyncio
async def test_tui_widgets_mount():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        assert app.query_one(TreeView) is not None
        assert app.query_one(TaskInput) is not None
        assert app.query_one("#report-content", Markdown) is not None
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tui_tree_view_nodes():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)

        tv.init_tree("root task")
        tv.upsert_node((), "root task", "running")
        tv.upsert_node((0,), "child A", "running")
        tv.upsert_node((1,), "child B", "done", elapsed=2.5)
        await pilot.pause(0.1)

        total, done, errors = tv.stats()
        assert total == 3
        assert done == 1
        assert errors == 0

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tui_tree_view_error_state():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)

        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "failing child", "error", error="connection timeout")
        await pilot.pause(0.1)

        _, _, errors = tv.stats()
        assert errors == 1

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tui_spinner_animates():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")

        tick_before = tv._tick
        await pilot.pause(0.5)
        tick_after = tv._tick
        assert tick_after != tick_before

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tui_reset_clears_tree():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "done", elapsed=1.0)

        tv.reset()
        await pilot.pause(0.1)
        assert tv._root is None
        assert tv._node_states == {}

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tui_clear_action():
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "done", elapsed=5.0)

        await pilot.press("ctrl+l")
        await pilot.pause(0.1)
        assert tv._root is None

        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tree_view_focus_highlight():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done", elapsed=1.0)
        tv.upsert_node((1,), "child B", "running")
        tv.set_focus_pointer((0,))
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        tv.set_focus_pointer((1,))
        await pilot.pause(0.1)
        assert tv._focus_pointer == (1,)
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tree_view_focus_navigation_down_arrow():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "done")
        tv.upsert_node((0,), "child A", "done")
        tv.upsert_node((1,), "child B", "done")
        tv.set_focus_pointer(())
        tv.focus()
        await pilot.pause(0.1)
        await pilot.press("down")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        await pilot.press("down")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (1,)
        await pilot.press("up")
        await pilot.pause(0.1)
        assert tv._focus_pointer == (0,)
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_tree_view_focus_render_shows_marker():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "running")
        tv.upsert_node((0,), "child A", "done")
        tv.set_focus_pointer((0,))
        await pilot.pause(0.1)
        rendered = str(tv._render_to_text())
        assert "►" in rendered
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_adapter_routes_token_event_to_focus_stream():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import TokenEvent, NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        from agent_tree.tui.adapter import TreeUIAdapter
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        router.publish(NodeStatusEvent(node_path=(), status="running", description="root"))
        router.publish(TokenEvent(node_path=(), text="model output"))
        await pilot.pause(0.2)
        assert "model output" in fs.get_text()
        adapter.stop()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_adapter_routes_status_event_to_tree_view():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    from agent_tree.tui.adapter import TreeUIAdapter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        router.publish(NodeStatusEvent(node_path=(0,), status="running", description="child"))
        await pilot.pause(0.2)
        total, _, _ = tv.stats()
        assert total >= 2
        adapter.stop()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_adapter_focus_switch_replays_history():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import TokenEvent, NodeStatusEvent
    from agent_tree.tui.router import EventRouter
    from agent_tree.tui.adapter import TreeUIAdapter
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        router = EventRouter()
        adapter = TreeUIAdapter(tv, fs, router)
        adapter.start()
        tv.init_tree("root")
        router.publish(NodeStatusEvent(node_path=(0,), status="running", description="A"))
        router.publish(TokenEvent(node_path=(0,), text="from A"))
        router.publish(NodeStatusEvent(node_path=(1,), status="running", description="B"))
        router.publish(TokenEvent(node_path=(1,), text="from B"))
        await pilot.pause(0.2)
        assert "from B" in fs.get_text()
        adapter.set_focus((0,))
        await pilot.pause(0.2)
        assert "from A" in fs.get_text()
        adapter.stop()
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_app_three_region_layout_mounts():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from textual.widgets import Markdown
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        report = app.query_one("#report-content", Markdown)
        assert tv is not None and fs is not None and report is not None
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_app_ctrl_f_toggles_auto_follow():
    from agent_tree.tui.app import TreeApp
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        assert app._router.auto_follow is True
        await pilot.press("ctrl+f")
        await pilot.pause(0.1)
        assert app._router.auto_follow is False
        await pilot.press("ctrl+f")
        await pilot.pause(0.1)
        assert app._router.auto_follow is True
        await pilot.press("ctrl+q")


@pytest.mark.asyncio
async def test_app_clear_resets_all_panels():
    from agent_tree.tui.app import TreeApp
    from agent_tree.tui.widgets import TreeView, FocusStreamView
    from agent_tree.events import TokenEvent
    app = TreeApp(model="openai:deepseek-v4-pro", max_depth=3, show_splash=False)
    async with app.run_test(headless=True, size=(120, 40)) as pilot:
        tv = app.query_one(TreeView)
        fs = app.query_one(FocusStreamView)
        tv.init_tree("root")
        tv.upsert_node((), "root", "done", elapsed=1.0)
        fs.render_event(TokenEvent(node_path=(), text="data"))
        await pilot.pause(0.1)
        await pilot.press("ctrl+l")
        await pilot.pause(0.1)
        assert tv._root is None
        assert fs.get_text().strip() == ""
        await pilot.press("ctrl+q")
