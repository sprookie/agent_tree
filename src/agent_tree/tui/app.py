from __future__ import annotations

import asyncio
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.widgets import Footer, Header, Label, Markdown, Static

from ..tree_executor import TreeExecutor
from ..tree_parser import TreeParser
from .adapter import TreeUIAdapter
from .router import EventRouter
from .widgets import TaskInput, TreeView, FocusStreamView


class TreeApp(App):
    """Agent Tree TUI — multi-level parallel sub-agent runner."""

    CSS_PATH = Path(__file__).parent / "styles.tcss"
    TITLE = "agent-tree"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+t", "focus_tree", "Tree", show=True),
        Binding("ctrl+i", "focus_input", "Input", show=True),
        Binding("ctrl+l", "clear_output", "Clear", show=True),
    ]

    def __init__(
        self,
        model: str | None = None,
        leaf_model: str | None = None,
        max_depth: int | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._model = model or os.environ.get("AGENT_TREE_MODEL", "openai:deepseek-v4-pro")
        self._leaf_model = leaf_model or os.environ.get("AGENT_TREE_LEAF_MODEL", "openai:deepseek-v4-flash")
        self._max_depth = max_depth or int(os.environ.get("AGENT_TREE_MAX_DEPTH", "3"))
        self._executor_task: asyncio.Task | None = None
        self._adapter_task: asyncio.Task | None = None
        self._adapter: TreeUIAdapter | None = None
        self._router: EventRouter | None = None

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="body"):
            with Horizontal(id="main-panels"):
                # Left: tree progress
                with Vertical(id="tree-panel"):
                    yield Label(" Tree Progress", id="tree-label")
                    yield TreeView()
                # Right: final report
                with Vertical(id="output-panel"):
                    yield Label(" Final Report", id="output-label")
                    with ScrollableContainer(id="output-scroll"):
                        yield Markdown("", id="output-content")
                    yield FocusStreamView()
            # Bottom: task input
            with Vertical(id="input-panel"):
                yield Label(" Task  (Ctrl+Enter to submit · Ctrl+Q to quit)", id="input-label")
                yield TaskInput()
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}"
        tree_view = self.query_one(TreeView)
        focus_stream = self.query_one(FocusStreamView)
        self._router = EventRouter()
        self._adapter = TreeUIAdapter(tree_view, focus_stream, self._router)
        self._adapter.start()
        self.query_one(TaskInput).focus()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_focus_tree(self) -> None:
        self.query_one(TreeView).focus()

    def action_focus_input(self) -> None:
        self.query_one(TaskInput).focus()

    def action_clear_output(self) -> None:
        self.query_one("#output-content", Markdown).update("")
        self.query_one(TreeView).reset()
        self._update_status("cleared")

    def action_submit_task(self) -> None:
        task_input = self.query_one(TaskInput)
        text = task_input.get_text().strip()
        if not text:
            return
        task_input.clear()
        # Cancel any running task
        for t in [self._executor_task, self._adapter_task]:
            if t and not t.done():
                t.cancel()
        self._executor_task = asyncio.create_task(self._run_task(text))

    # ------------------------------------------------------------------
    # Task execution
    # ------------------------------------------------------------------

    async def _run_task(self, text: str) -> None:
        assert self._adapter is not None

        parser = TreeParser()
        tree = parser.parse(text)

        self.query_one(TreeView).init_tree(tree.description)
        self.query_one("#output-content", Markdown).update("*Running…*")
        self._update_status("running")

        # Fresh router buffers for this run
        assert self._router is not None
        self._router.reset()

        executor = TreeExecutor(
            self._model,
            leaf_model=self._leaf_model,
            max_depth=self._max_depth,
            event_queue=self._router,
        )

        try:
            result = await executor.execute(tree)
            self.query_one("#output-content", Markdown).update(result)
            total, done, errors = self.query_one(TreeView).stats()
            self._update_status(f"done — {done}/{total} nodes · {errors} errors")
        except Exception as exc:
            self.query_one("#output-content", Markdown).update(
                f"**Error:** {exc}"
            )
            self._update_status(f"error: {exc}")

    def _update_status(self, msg: str) -> None:
        try:
            self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}  [{msg}]"
        except Exception:
            pass
