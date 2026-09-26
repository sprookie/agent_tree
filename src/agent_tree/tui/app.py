from __future__ import annotations

import asyncio
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.widgets import Footer, Header, Label, Markdown, Static

from ..tree_executor import TreeExecutor
from ..tree_parser import ParseReport, TreeParser
from ..tree_planner import TreePlanner
from .adapter import TreeUIAdapter
from .router import EventRouter
from .splash import SplashScreen
from .themes import DEFAULT_THEME, install_theme
from .widgets import TaskInput, TreeView, FocusStreamView


class TreeApp(App):
    """Agent Tree TUI — multi-level parallel sub-agent runner with observability."""

    CSS_PATH = Path(__file__).parent / "styles.tcss"
    TITLE = "agent-tree"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+t", "focus_tree", "Tree", show=True),
        Binding("ctrl+i", "focus_input", "Input", show=True),
        Binding("ctrl+l", "clear_output", "Clear", show=True),
        Binding("ctrl+f", "toggle_auto_follow", "Follow", show=True),
    ]

    def __init__(
        self,
        model: str | None = None,
        leaf_model: str | None = None,
        max_depth: int | None = None,
        theme: str | None = None,
        show_splash: bool | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self._model = model or os.environ.get("AGENT_TREE_MODEL", "openai:deepseek-v4-pro")
        self._leaf_model = leaf_model or os.environ.get("AGENT_TREE_LEAF_MODEL", "openai:deepseek-v4-flash")
        self._max_depth = max_depth or int(os.environ.get("AGENT_TREE_MAX_DEPTH", "3"))
        self._theme_name = theme or os.environ.get("AGENT_TREE_THEME", DEFAULT_THEME)
        # 主题必须在 __init__ 注册：CSS 变量解析发生在挂载阶段，早于 on_mount
        install_theme(self, self._theme_name)
        # 启动画面默认开启，可用 env 或参数关闭（测试中应关闭）
        if show_splash is None:
            show_splash = os.environ.get("AGENT_TREE_SPLASH", "1") not in ("0", "false", "no")
        self._show_splash = show_splash
        self._executor_task: asyncio.Task | None = None
        self._router = EventRouter()
        self._adapter: TreeUIAdapter | None = None
        # 计划预览状态：提交后先展示待执行计划，确认才真正执行
        self._plan_report: ParseReport | None = None
        self._plan_text: str = ""
        self._plan_mode: bool = False
        self._plan_busy: bool = False

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Header(icon="▞▚")
        with Vertical(id="body"):
            with Horizontal(id="main-panels"):
                # Left: tree progress
                with Vertical(id="tree-panel"):
                    yield Label(" ◆ Tree Progress", id="tree-label")
                    yield Static("", id="plan-banner")
                    yield TreeView()
                # Right: top=focus stream, bottom=report
                with Vertical(id="right-panel"):
                    with Vertical(id="focus-panel"):
                        yield Label(" ◇ Focus Stream", id="focus-label")
                        yield FocusStreamView()
                    with Vertical(id="report-panel"):
                        yield Label(" ▤ Final Report", id="report-label")
                        with ScrollableContainer(id="report-scroll"):
                            yield Markdown("", id="report-content")
            # Bottom: task input
            with Vertical(id="input-panel"):
                yield Label(" ✎ Task  ·  Ctrl+Enter 预览计划  ·  Ctrl+Q 退出", id="input-label")
                yield TaskInput()
        yield Footer()

    def on_mount(self) -> None:
        self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}"
        tree_view = self.query_one(TreeView)
        focus_stream = self.query_one(FocusStreamView)
        self._adapter = TreeUIAdapter(tree_view, focus_stream, self._router)
        self._adapter.start()
        self.query_one(TaskInput).focus()
        if self._show_splash:
            self.push_screen(SplashScreen())

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_focus_tree(self) -> None:
        self.query_one(TreeView).focus()

    def action_focus_input(self) -> None:
        self.query_one(TaskInput).focus()

    def action_clear_output(self) -> None:
        self._exit_plan()
        self.query_one("#report-content", Markdown).update("")
        self.query_one(TreeView).reset()
        self.query_one(FocusStreamView).clear()
        self._router.reset()
        self._update_status("cleared")

    def action_toggle_auto_follow(self) -> None:
        if self._router.auto_follow:
            self._router.set_focus(self._router.get_focus())
        else:
            self._router.enable_auto_follow()
        self._update_status("auto-follow " + ("on" if self._router.auto_follow else "off"))

    def action_submit_task(self) -> None:
        task_input = self.query_one(TaskInput)
        text = task_input.get_text().strip()
        if not text:
            return
        # 不直接执行：先进入计划预览，由用户确认（Enter）后才跑
        report = TreeParser().parse_report(text)
        self._enter_plan(report, text)

    # ------------------------------------------------------------------
    # Plan preview (P0) — 提交 → 预览 → 确认执行
    # ------------------------------------------------------------------

    _SOURCE_LABEL = {"explicit": "@tree 标记", "list": "自动识别列表", "flat": "单任务"}

    def _enter_plan(self, report: ParseReport, text: str) -> None:
        """展示待执行计划（全 pending 树），等待用户确认。"""
        self._plan_report = report
        self._plan_text = text
        self._plan_mode = True
        self._plan_busy = False

        self.query_one(TreeView).load_plan(report.tree)
        self.query_one(FocusStreamView).clear()
        self.query_one("#report-content", Markdown).update(self._plan_markdown(report))
        self._show_banner(self._plan_banner_text(report))
        self._update_status("plan — 待确认执行")
        self.query_one(TreeView).focus()

    def _exit_plan(self) -> None:
        self._plan_mode = False
        self._plan_report = None
        self._plan_busy = False
        try:
            self.query_one("#plan-banner", Static).remove_class("visible")
        except Exception:
            pass

    def _show_banner(self, text: str) -> None:
        banner = self.query_one("#plan-banner", Static)
        banner.update(text)
        banner.add_class("visible")

    @classmethod
    def _plan_banner_text(cls, report: ParseReport) -> str:
        hint = (
            "Enter 直接执行 · D 让 AI 拆解为树 · Esc 返回编辑"
            if report.is_flat
            else "Enter 执行 · D 让 AI 重新拆解 · Esc 返回编辑"
        )
        warn = f" · ⚠ {len(report.warnings)} 条提示" if report.warnings else ""
        return f"◆ PLAN · {cls._SOURCE_LABEL[report.source]} · {report.summary()}{warn}　　{hint}"

    @classmethod
    def _plan_markdown(cls, report: ParseReport) -> str:
        lines = [
            "### 计划预览（尚未执行）",
            f"- 来源：{cls._SOURCE_LABEL[report.source]}",
            f"- 规模：{report.summary()}",
        ]
        if report.warnings:
            lines += ["", "**解析提示**"]
            lines += [f"- {w}" for w in report.warnings]
        lines += [
            "",
            "按 **Enter** 执行 · 按 **D** 让 AI 拆解为子树 · 按 **Esc** 返回编辑",
        ]
        return "\n".join(lines)

    def action_plan_run(self) -> None:
        """确认执行当前计划。"""
        if not self._plan_mode or self._plan_busy:
            return
        text = self._plan_text
        self._exit_plan()
        self.query_one(TaskInput).clear()
        if self._executor_task and not self._executor_task.done():
            self._executor_task.cancel()
        self._executor_task = asyncio.create_task(self._run_task(text))

    def action_plan_edit(self) -> None:
        """返回编辑：丢弃预览但保留输入文本。"""
        if not self._plan_mode:
            return
        self._exit_plan()
        self.query_one(TreeView).reset()
        self.query_one("#report-content", Markdown).update("")
        self._update_status("editing")
        self.query_one(TaskInput).focus()

    async def action_plan_decompose(self) -> None:
        """用 root model 把当前任务拆解成树（一次模型调用），再回到预览。"""
        if not self._plan_mode or self._plan_busy:
            return
        self._plan_busy = True
        self._show_banner("◆ PLAN · AI 拆解中…（一次模型调用，请稍候）")
        self._update_status("plan — AI decomposing…")
        try:
            report = await TreePlanner(self._model).decompose(self._plan_text)
        finally:
            self._plan_busy = False
        self._enter_plan(report, self._plan_text)

    # ------------------------------------------------------------------
    # Task execution
    # ------------------------------------------------------------------

    async def _run_task(self, text: str) -> None:
        assert self._adapter is not None

        report = TreeParser().parse_report(text)
        tree = report.tree

        # 计划树整体载入（全部 pending），执行事件会逐节点点亮
        self.query_one(TreeView).load_plan(tree)
        self.query_one(FocusStreamView).clear()
        self.query_one("#report-content", Markdown).update("*Running…*")
        self._update_status("running")

        self._router.reset()
        self._adapter.enable_auto_follow()

        executor = TreeExecutor(
            self._model,
            leaf_model=self._leaf_model,
            max_depth=self._max_depth,
            event_queue=self._router,
        )

        try:
            result = await executor.execute(tree)
            self.query_one("#report-content", Markdown).update(result)
            total, done, errors = self.query_one(TreeView).stats()
            self._update_status(f"done — {done}/{total} nodes · {errors} errors")
        except Exception as exc:
            self.query_one("#report-content", Markdown).update(f"**Error:** {exc}")
            self._update_status(f"error: {exc}")
        finally:
            # 交还焦点，便于继续输入下一个任务
            try:
                self.query_one(TaskInput).focus()
            except Exception:
                pass

    def _update_status(self, msg: str) -> None:
        try:
            self.sub_title = f"{self._model} / leaf:{self._leaf_model}  depth={self._max_depth}  [{msg}]"
        except Exception:
            pass