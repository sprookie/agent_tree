"""TreeApp —— 磷光生长终端主应用。

布局（参考 ``ref_tui`` 设计稿第二屏）::

    TopBar(品牌/路径/终端状态 + 标签/会话/活跃)
    ┌ AGENT TREE ─────┬ <node> @ <id> ─────────┬ NODE INSPECTOR ─┐
    │ 树 + 预算条     │ TASK / 面包屑 + 日志流  │ 字段 + 上下文条  │
    │                 │ 工具结果卡 + FOLLOW     │ EVENT STREAM    │
    └─────────────────┴────────────────────────┴─────────────────┘
    TASK 输入（保留本项目的任务提交 + 计划预览）
    命令栏  ❯ attach <node> --follow            NORMAL · / command
    状态栏  ^P hold  ENTER inspect  TAB pane  / command  F filter  ? help  Q quit

交互模型（参考 ``src/ui/app.ts``）：
- ``↑/k ↓/j`` 选择、``←/h`` 父节点、``→/l/Space`` 折叠、``Tab`` 切面板
- ``Enter`` 检查选中节点、``/`` 命令模式、``F`` 过滤、``?`` 帮助、``Q`` 退出
- ``1..5`` 切换标签页（tree / logs / diff / trace / report）
- ``Ctrl-P`` hold 事件流（暂停显示、继续采集，恢复时重放）

本项目特有的能力（参考实现没有）：任务输入 + **计划预览**
（提交 → 预览全 pending 树 → Enter 执行 / D 让 AI 拆解 / Esc 返回编辑）。
"""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.widgets import Label, Markdown, Static, TextArea

from .. import __version__
from ..events import StreamEvent
from ..tree_executor import TreeExecutor
from ..tree_parser import ParseReport, TreeParser
from ..tree_planner import TreePlanner
from .adapter import TreeUIAdapter
from .boot import BootScreen
from .commands import Command, parse_command
from .help_overlay import HelpScreen
from .logs import LogStore
from .metrics import SessionMetrics
from .render import fit
from .router import EventRouter
from .state import TABS, UiState, descendant_ids, node_path_labels
from .themes import DEFAULT_THEME, available_themes, install_theme
from .widgets import (
    CommandBar,
    DiffView,
    FocusStreamView,
    InspectorView,
    StatusFooter,
    TaskInput,
    TopBar,
    TraceView,
    TreeView,
)

_SOURCE_LABEL = {
    "explicit": "@tree marker",
    "list": "auto-detected list",
    "flat": "single task",
}


class TreeApp(App):
    """Agent Tree TUI — multi-level parallel sub-agent runner with observability."""

    CSS_PATH = Path(__file__).parent / "styles.tcss"
    TITLE = "agent-tree"
    # Textual 内置命令面板占用 ctrl+p；本项目用 ctrl+p 做 hold（参考设计），
    # 命令入口统一走底部命令栏（`/`）。把面板挪到一个不冲突的键上。
    COMMAND_PALETTE_BINDING = "ctrl+backslash"

    BINDINGS = [
        Binding("ctrl+q", "quit", "Quit"),
        Binding("ctrl+t", "focus_tree", "Tree", show=False),
        Binding("ctrl+i", "focus_input", "Input", show=False),
        Binding("ctrl+l", "clear_output", "Clear", show=False),
        Binding("ctrl+f", "toggle_auto_follow", "Follow", show=False),
        Binding("ctrl+p", "toggle_hold", "Hold", show=False),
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
        self._leaf_model = leaf_model or os.environ.get(
            "AGENT_TREE_LEAF_MODEL", "openai:deepseek-v4-flash"
        )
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
        self._logs = LogStore()
        self._metrics = SessionMetrics.from_env()
        self._ui = UiState()
        self._adapter: TreeUIAdapter | None = None
        self._dirty = False
        self._last_size: tuple[int, int] | None = None
        self._task_label = "idle"
        # 计划预览状态：提交后先展示待执行计划，确认才真正执行
        self._plan_report: ParseReport | None = None
        self._plan_text: str = ""
        self._plan_mode: bool = False
        self._plan_busy: bool = False
        self._plan_paths: dict[tuple[int, ...], str] = {}

    # ------------------------------------------------------------------
    # Layout
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield TopBar()
        with Vertical(id="body"):
            yield Static("", id="plan-banner")
            with Horizontal(id="panes"):
                with Vertical(id="tree-col"):
                    yield TreeView()
                with Vertical(id="output-col"):
                    yield FocusStreamView(self._logs)
                    yield DiffView()
                    yield TraceView()
                    with ScrollableContainer(id="report-pane"):
                        yield Markdown("", id="report-content")
                with Vertical(id="inspector-col"):
                    yield InspectorView()
            with Vertical(id="task-panel"):
                yield Label(
                    " ✎ TASK  ·  Ctrl+Enter preview plan  ·  Ctrl+I focus  ·  Ctrl+Q quit",
                    id="task-label",
                )
                yield TaskInput()
        yield CommandBar()
        yield StatusFooter()

    def on_mount(self) -> None:
        tree_view = self.query_one(TreeView)
        tree_view.bind_state(self._ui)
        output = self.query_one(FocusStreamView)
        trace = self.query_one(TraceView)

        self._adapter = TreeUIAdapter(
            tree_view,
            output,
            self._router,
            state=self._ui,
            metrics=self._metrics,
            trace=trace,
            on_change=self._mark_dirty,
            model=self._model,
        )
        self._adapter.start()
        self.set_interval(0.05, self._flush)
        self._apply_layout()
        self._refresh_panes()
        self.query_one(TaskInput).focus()
        if self._show_splash:
            self.push_screen(
                BootScreen(
                    model=self._model,
                    leaf_model=self._leaf_model,
                    max_depth=self._max_depth,
                    theme_name=self._theme_name,
                    version=__version__,
                )
            )

    def on_resize(self, event) -> None:
        self._apply_layout()
        self._refresh_panes()

    # ------------------------------------------------------------------
    # 布局 / 刷新
    # ------------------------------------------------------------------

    def _apply_layout(self) -> None:
        """响应式断点 + 标签页显隐（参考 computeLayout）。"""
        try:
            width = self.size.width
        except Exception:
            width = 120
        tab = self._ui.tab
        tree_col = self.query_one("#tree-col")
        inspector_col = self.query_one("#inspector-col")
        output = self.query_one(FocusStreamView)
        diff = self.query_one(DiffView)
        trace = self.query_one(TraceView)
        report = self.query_one("#report-pane")

        def show(widget, visible: bool) -> None:
            widget.styles.display = "block" if visible else "none"

        if tab == "tree":
            show(tree_col, width >= 72)
            show(inspector_col, width >= 108)
            show(output, True)
            show(diff, False)
            show(trace, False)
            show(report, False)
        elif tab == "logs":
            show(tree_col, False)
            show(inspector_col, False)
            show(output, True)
            show(diff, False)
            show(trace, False)
            show(report, False)
        elif tab == "diff":
            show(tree_col, False)
            show(inspector_col, False)
            show(output, False)
            show(diff, True)
            show(trace, False)
            show(report, False)
        elif tab == "trace":
            show(tree_col, False)
            show(inspector_col, False)
            show(output, False)
            show(diff, False)
            show(trace, True)
            show(report, False)
        elif tab == "report":
            show(tree_col, False)
            show(inspector_col, False)
            show(output, False)
            show(diff, False)
            show(trace, False)
            show(report, True)

        # 面板焦点样式
        try:
            self.query_one(TreeView).set_class(self._ui.focus == "tree", "pane-focus")
        except Exception:
            pass

    def _mark_dirty(self, event: StreamEvent | None = None) -> None:
        self._dirty = True

    def _flush(self) -> None:
        # 尺寸变化时重新应用响应式断点（App 未必收到 on_resize）
        try:
            size = (self.size.width, self.size.height)
        except Exception:
            size = None
        if size and size != self._last_size:
            self._last_size = size
            self._apply_layout()
            self._dirty = True
        if self._dirty:
            self._dirty = False
            self._refresh_panes()

    def _node_model(self, path: tuple[int, ...]) -> str:
        return self._leaf_model if len(path) >= self._max_depth else self._model

    def _refresh_panes(self) -> None:
        """把 UiState + 树/日志/指标同步到各面板。"""
        try:
            tree_view = self.query_one(TreeView)
            output = self.query_one(FocusStreamView)
            inspector = self.query_one(InspectorView)
            topbar = self.query_one(TopBar)
            command_bar = self.query_one(CommandBar)
            footer = self.query_one(StatusFooter)
            diff = self.query_one(DiffView)
        except Exception:
            return

        nodes = tree_view._node_states
        selected = self._ui.selected if self._ui.selected in nodes else ()
        scope_root = () if self._ui.tab == "logs" else selected
        descendants = descendant_ids(nodes, scope_root) if nodes else {scope_root}
        output.set_scope(scope_root, descendants)
        output.set_filter(self._ui.log_filter)

        node = nodes.get(selected)
        label = node.description if node else "—"
        status = node.status if node else ""
        display_status = "queued" if status == "pending" else status
        try:
            output.border_title = f"{fit(label, 24)} @ {tree_view.node_id(selected)}"
            output.border_subtitle = "OUTPUT  CONTEXT  TOOLS"
        except Exception:
            pass
        output.set_context(
            task_path=node_path_labels(nodes, selected) if nodes else "",
            status=display_status,
            follow=not self._ui.paused,
        )

        # ── 检查器 ──
        metrics = self._metrics.node(selected)
        state_detail = ""
        for entry in reversed(self._logs.all()):
            if entry.node_path == selected:
                state_detail = entry.event_name()
                break
        inspector.set_title("NODE INSPECTOR", "HELD" if self._ui.paused else "LIVE")
        inspector.set_node(
            model=self._node_model(selected),
            status=display_status or "—",
            state_detail=state_detail,
            elapsed=(node.elapsed if node and node.elapsed else metrics.elapsed),
            tokens_in=metrics.input_tokens,
            tokens_out=metrics.output_tokens,
            cost=metrics.cost_usd if self._metrics.cost_known else None,
            workdir=os.getcwd(),
        )
        inspector.set_context(self._metrics.context_used, self._metrics.context_limit)
        inspector.set_events(self._logs.recent(8))

        # ── 顶栏 / 树底部 / 状态栏 ──
        total, done, errors = tree_view.stats()
        running, pending, depth = tree_view.counts()
        try:
            tree_view.border_title = "AGENT TREE"
            tree_view.border_subtitle = f"{total} nodes / {running} active"
        except Exception:
            pass
        tree_view.set_budget(self._metrics.context_used, self._metrics.context_limit, errors=errors)
        try:
            topbar.set_state(
                tab=self._ui.tab,
                session_id=self._metrics.session_id,
                session_label=self._task_label,
                session_seconds=self._metrics.session_seconds,
                active=running,
                errors=errors,
                paused=self._ui.paused,
                model=self._model.split(":")[-1],
                max_depth=self._max_depth,
                cwd=os.getcwd(),
                size=(self.size.width, self.size.height),
            )
        except Exception:
            pass
        command_bar.set_state(
            command=self._ui.command,
            command_mode=self._ui.command_mode,
            placeholder=f"attach {tree_view.node_id(selected)} --follow",
        )
        footer.set_meta(
            f"main*  UTF-8  {'HELD' if self._ui.paused else 'LIVE'}",
            warning=self._ui.paused,
        )
        footer.set_message(self._ui.message)

        # ── diff 面板 ──
        if self._plan_paths:
            diff.set_plan(self._plan_paths)
            actual = {
                path: (n.status, n.description, n.error or "")
                for path, n in nodes.items()
            }
            diff.set_actual(actual)
            diff.set_extra(
                [
                    (path, n.description)
                    for path, n in nodes.items()
                    if path not in self._plan_paths
                ]
            )

    # ------------------------------------------------------------------
    # 键盘（参考 app.ts handleKey）
    # ------------------------------------------------------------------

    def on_key(self, event) -> None:
        key = event.key
        focused = self.focused
        typing = isinstance(focused, TextArea)

        if self._ui.command_mode:
            self._handle_command_key(event)
            return

        if self._plan_mode and not typing:
            if key == "enter":
                event.stop()
                self.action_plan_run()
                return
            if key == "escape":
                event.stop()
                self.action_plan_edit()
                return
            if key in ("d", "D"):
                event.stop()
                # async action：按键回调里必须显式调度，否则协程不会被执行
                asyncio.create_task(self.action_plan_decompose())
                return

        if typing:
            return

        tree_view = self.query_one(TreeView)
        handled = True
        match key:
            case "up" | "k":
                tree_view.move_focus(-1)
            case "down" | "j":
                tree_view.move_focus(1)
            case "left" | "h":
                tree_view.select_parent()
            case "right" | "l" | "space":
                tree_view.toggle_selected()
            case "tab":
                self._cycle_pane(reverse=False)
            case "shift+tab" | "backtab":
                self._cycle_pane(reverse=True)
            case "enter":
                self._set_pane("output")
                self._ui.message = f"inspecting {tree_view.node_id(self._ui.selected)}"
            case "slash":
                self._enter_command_mode("/")
            case "f":
                self._enter_command_mode("/filter ")
            case "question_mark":
                # 延后到本次按键处理结束后再压栈，否则新浮层会立刻收到同一个 ?
                self.call_after_refresh(self._toggle_help)
            case "q":
                self.exit()
            case "1" | "2" | "3" | "4" | "5":
                self._set_tab(TABS[int(key) - 1])
            case _:
                handled = False

        if handled:
            event.stop()
            self._refresh_panes()

    def _cycle_pane(self, *, reverse: bool) -> None:
        from .state import cycle_focus

        inspector_visible = self.size.width >= 108
        cycle_focus(self._ui, reverse=reverse, inspector_visible=inspector_visible)
        self._set_pane(self._ui.focus)

    def _toggle_help(self) -> None:
        """打开 / 关闭帮助浮层（? 键）。"""
        if isinstance(self.screen, HelpScreen):
            self.pop_screen()
        else:
            self.push_screen(HelpScreen())

    def _set_pane(self, pane: str) -> None:
        self._ui.focus = pane  # type: ignore[assignment]
        target = {
            "tree": TreeView,
            "output": FocusStreamView,
            "inspector": InspectorView,
        }.get(pane)
        if target is not None:
            try:
                self.query_one(target).focus()
            except Exception:
                pass
        self._apply_layout()

    def _set_tab(self, tab: str) -> None:
        self._ui.tab = tab  # type: ignore[assignment]
        self._ui.message = f"tab: {tab}"
        if self._adapter is not None:
            # logs 标签页看整棵树；其余看选中分支
            self._adapter.set_scope_mode("all" if tab == "logs" else "selection")
        self._apply_layout()
        self._refresh_panes()

    # ------------------------------------------------------------------
    # 命令模式
    # ------------------------------------------------------------------

    def _enter_command_mode(self, prefix: str = "/") -> None:
        self._ui.command_mode = True
        self._ui.command = prefix
        try:
            self.query_one(CommandBar).focus()
        except Exception:
            pass
        self._refresh_panes()

    def _handle_command_key(self, event) -> None:
        key = event.key
        if key == "escape":
            self._ui.command_mode = False
            self._ui.command = ""
        elif key == "backspace":
            self._ui.command = self._ui.command[:-1]
        elif key == "enter":
            command = parse_command(self._ui.command)
            self._ui.command_mode = False
            self._ui.command = ""
            self._execute(command)
        elif getattr(event, "is_printable", False) and event.character:
            self._ui.command += event.character
        else:
            return
        event.stop()
        try:
            self.query_one(TreeView).focus()
        except Exception:
            pass
        self._refresh_panes()

    def _execute(self, command: Command) -> None:
        tree_view = self.query_one(TreeView)
        match command.type:
            case "quit":
                self.exit()
            case "pause":
                self._set_hold(True)
            case "resume":
                self._set_hold(False)
            case "help":
                self.push_screen(HelpScreen())
            case "clear":
                self.action_clear_output()
            case "clear-filter":
                self._ui.log_filter = ""
                self._ui.message = "log filter cleared"
            case "filter":
                self._ui.log_filter = command.argument
                self._ui.message = f"filtering: {command.argument}"
            case "theme":
                if command.argument in available_themes():
                    install_theme(self, command.argument)
                    self._theme_name = command.argument
                    self._ui.message = f"theme: {command.argument}"
                    self._refresh_panes()
                else:
                    self._ui.message = (
                        f"unknown theme {command.argument} "
                        f"(available: {', '.join(available_themes())})"
                    )
            case "focus":
                self._set_pane(command.argument)
                self._ui.message = f"focus: {command.argument}"
            case "attach":
                needle = command.argument.lower()
                found = next(
                    (
                        path
                        for path, node in tree_view._node_states.items()
                        if tree_view.node_id(path).lower() == needle
                        or needle in node.description.lower()
                    ),
                    None,
                )
                if found is None:
                    self._ui.message = f"node not found: {command.argument}"
                else:
                    self._adapter.set_focus(found) if self._adapter else None
                    self._set_pane("output")
                    self._ui.message = f"attached {tree_view.node_id(found)}"
            case "task":
                self._submit_text(command.argument)
            case "unknown":
                self._ui.message = f"unknown command: {command.raw}"
        self._refresh_panes()

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_focus_tree(self) -> None:
        self._set_pane("tree")

    def action_focus_input(self) -> None:
        self.query_one(TaskInput).focus()

    def action_clear_output(self) -> None:
        self._exit_plan()
        self.query_one("#report-content", Markdown).update("")
        self.query_one(TreeView).reset()
        self.query_one(FocusStreamView).clear()
        self.query_one(TraceView).clear()
        self._router.reset()
        self._metrics.restart()
        self._plan_paths = {}
        self._task_label = "idle"
        self._ui.message = "cleared"
        self._refresh_panes()

    def action_toggle_auto_follow(self) -> None:
        if self._router.auto_follow:
            self._router.set_focus(self._router.get_focus())
        else:
            self._router.enable_auto_follow()
        self._ui.message = "auto-follow " + ("on" if self._router.auto_follow else "off")
        self._refresh_panes()

    def action_toggle_hold(self) -> None:
        self._set_hold(not self._ui.paused)

    def _set_hold(self, held: bool) -> None:
        self._ui.paused = held
        if self._adapter is not None:
            self._adapter.set_paused(held)
        self._ui.message = (
            "event stream held — still collecting, Ctrl-P to resume"
            if held
            else "event stream resumed"
        )
        self._refresh_panes()

    def action_submit_task(self) -> None:
        text = self.query_one(TaskInput).get_text().strip()
        if not text:
            return
        self._submit_text(text)

    def _submit_text(self, text: str) -> None:
        """解析并进入计划预览（不直接执行）。"""
        report = TreeParser().parse_report(text)
        self._enter_plan(report, text)

    # ------------------------------------------------------------------
    # Plan preview (P0) — 提交 → 预览 → 确认执行
    # ------------------------------------------------------------------

    def _enter_plan(self, report: ParseReport, text: str) -> None:
        """展示待执行计划（全 pending 树），等待用户确认。"""
        self._plan_report = report
        self._plan_text = text
        self._plan_mode = True
        self._plan_busy = False
        self._plan_paths = {
            node.node_path: node.description for node in report.tree.iter_all()
        }

        self.query_one(TreeView).load_plan(report.tree)
        self.query_one(FocusStreamView).clear()
        self.query_one("#report-content", Markdown).update(self._plan_markdown(report))
        self._show_banner(self._plan_banner_text(report))
        self._ui.message = "plan ready — Enter run · D AI decompose · Esc edit"
        self._task_label = fit(report.tree.description, 28)
        self._set_pane("tree")
        self._refresh_panes()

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

    @staticmethod
    def _plan_banner_text(report: ParseReport) -> str:
        hint = (
            "Enter run as-is · D let AI split it · Esc edit"
            if report.is_flat
            else "Enter run · D AI re-split · Esc edit"
        )
        head = (
            f"◆ PLAN · {_SOURCE_LABEL[report.source]} · {report.summary()}"
            f"　　{hint}"
        )
        notes = [f"⚠ {w}" for w in report.warnings[:2]]
        return "\n".join([head, *notes])

    @staticmethod
    def _plan_markdown(report: ParseReport) -> str:
        lines = [
            "### PLAN PREVIEW (not started)",
            f"- source: {_SOURCE_LABEL[report.source]}",
            f"- size: {report.summary()}",
        ]
        if report.warnings:
            lines += ["", "**parser notes**"]
            lines += [f"- {w}" for w in report.warnings]
        lines += [
            "",
            "Press **Enter** to run · **D** to let AI decompose · **Esc** to edit",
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
        self._plan_paths = {}
        self._ui.message = "editing — Ctrl+Enter to preview again"
        self.query_one(TaskInput).focus()
        self._refresh_panes()

    async def action_plan_decompose(self) -> None:
        """用 root model 把当前任务拆解成树（一次模型调用），再回到预览。"""
        if not self._plan_mode or self._plan_busy:
            return
        self._plan_busy = True
        self._show_banner("◆ PLAN · AI decomposing… (one model call)")
        self._ui.message = "plan — AI decomposing…"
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
        self._plan_paths = {node.node_path: node.description for node in tree.iter_all()}

        # 计划树整体载入（全部 pending），执行事件会逐节点点亮
        self.query_one(TreeView).load_plan(tree)
        self.query_one(FocusStreamView).clear()
        self.query_one(TraceView).clear()
        self.query_one("#report-content", Markdown).update("*Running…*")
        self._task_label = fit(tree.description, 28)
        self._ui.message = "running"

        self._router.reset()
        self._metrics.restart()
        self._adapter.enable_auto_follow()
        self._refresh_panes()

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
            self._ui.message = f"done — {done}/{total} nodes · {errors} errors · press 5 for report"
        except Exception as exc:
            self.query_one("#report-content", Markdown).update(f"**Error:** {exc}")
            self._ui.message = f"error: {exc}"
        finally:
            self._refresh_panes()
            try:
                self.query_one(TaskInput).focus()
            except Exception:
                pass

    def _update_status(self, msg: str) -> None:
        """兼容旧调用：写入状态栏消息。"""
        self._ui.message = msg
        try:
            self.query_one(StatusFooter).set_message(msg)
        except Exception:
            pass
