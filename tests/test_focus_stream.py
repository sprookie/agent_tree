from __future__ import annotations

import pytest

from agent_tree.events import (
    NodeStatusEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
    ThinkingEvent,
    DelegationEvent,
)
from agent_tree.tui.widgets.focus_stream import FocusStreamView


@pytest.mark.asyncio
async def test_focus_stream_mounts():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        assert fs is not None


@pytest.mark.asyncio
async def test_render_token_event_appends_text():
    from textual.app import App, ComposeResult
    from textual.widgets import Static

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="Hello "))
        fs.render_event(TokenEvent(node_path=(), text="world"))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "Hello" in content
        assert "world" in content


@pytest.mark.asyncio
async def test_render_tool_call_shows_arrow_and_name():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ToolCallEvent(
            node_path=(), tool_name="execute", args_preview="find .", call_id="c1",
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "execute" in content
        assert "find" in content
        assert "→" in content


@pytest.mark.asyncio
async def test_render_tool_result_shows_left_arrow():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ToolResultEvent(
            node_path=(), call_id="c1", result_preview="12 files", is_error=False,
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "12 files" in content
        assert "←" in content


@pytest.mark.asyncio
async def test_render_delegation_shows_child_path():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(DelegationEvent(
            node_path=(), child_path=(0, 1), description="analyze I/O",
        ))
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "analyze I/O" in content
        assert "(0, 1)" in content


@pytest.mark.asyncio
async def test_thinking_event_is_collapsed_by_default():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ThinkingEvent(node_path=(), text="secret reasoning"))
        await pilot.pause(0.1)
        content = fs.get_text()
        # Collapsed: header visible, content hidden
        assert "thinking" in content.lower()
        assert "secret reasoning" not in content


@pytest.mark.asyncio
async def test_thinking_event_expand_shows_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(ThinkingEvent(node_path=(), text="secret reasoning"))
        fs.expand_last_thinking()
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "secret reasoning" in content


@pytest.mark.asyncio
async def test_replay_history_replaces_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="old"))
        await pilot.pause(0.1)
        history = [
            NodeStatusEvent(node_path=(), status="running"),
            TokenEvent(node_path=(), text="replayed"),
        ]
        fs.replay_history(history)
        await pilot.pause(0.1)
        content = fs.get_text()
        assert "replayed" in content
        assert "old" not in content


@pytest.mark.asyncio
async def test_clear_resets_content():
    from textual.app import App, ComposeResult

    class _App(App):
        def compose(self) -> ComposeResult:
            yield FocusStreamView()

    async with _App().run_test(headless=True, size=(80, 20)) as pilot:
        fs = pilot.app.query_one(FocusStreamView)
        fs.render_event(TokenEvent(node_path=(), text="data"))
        fs.clear()
        await pilot.pause(0.1)
        assert fs.get_text() == "" or fs.get_text().strip() == ""