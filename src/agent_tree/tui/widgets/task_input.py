from __future__ import annotations

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.widget import Widget
from textual.widgets import Static, TextArea

from ...tree_parser import ParseReport, TreeParser

_PLACEHOLDER = """\
@tree
Analyse the Linux kernel scheduler
  - Analyse CFS core logic
      - Key data structures
      - Scheduling entry functions
  - Analyse real-time scheduling
      - FIFO/RR implementation\
"""

_SOURCE_LABEL = {
    "explicit": "@tree marker",
    "list": "auto-detected list",
    "flat": "single task",
}


class TaskInput(Widget):
    """Multi-line task input with @tree syntax support.

    Ctrl+Enter 提交 → 进入计划预览。Tab 插入 2 空格缩进。
    底部实时显示解析结果（层级 / 节点数 / 缩进提示）。
    """

    DEFAULT_CSS = """
    TaskInput {
        height: auto;
        min-height: 6;
        max-height: 15;
    }
    TaskInput TextArea {
        height: auto;
        min-height: 5;
        max-height: 13;
        border: none;
    }
    TaskInput #parse-status {
        height: 1;
        color: $text-muted;
        padding: 0 1;
    }
    TaskInput #parse-status.warn {
        color: $warning;
    }
    """

    BINDINGS = [
        Binding("ctrl+enter", "submit", "Submit", show=True, priority=True),
    ]

    def compose(self) -> ComposeResult:
        ta = TextArea(id="task-textarea")
        ta.load_text(_PLACEHOLDER)
        yield ta
        yield Static("", id="parse-status")

    def on_mount(self) -> None:
        # Select all placeholder text so first keystroke replaces it
        ta = self.query_one("#task-textarea", TextArea)
        ta.select_all()
        self._refresh_status()

    def get_text(self) -> str:
        try:
            return self.query_one("#task-textarea", TextArea).text
        except Exception:
            return ""

    def clear(self) -> None:
        try:
            self.query_one("#task-textarea", TextArea).clear()
        except Exception:
            pass
        self._refresh_status()

    # ------------------------------------------------------------------
    # Live parse feedback (P1)
    # ------------------------------------------------------------------

    @on(TextArea.Changed)
    def _on_text_changed(self) -> None:
        self._refresh_status()

    def parse_report(self) -> ParseReport | None:
        """当前输入的解析报告（空输入返回 None）。"""
        text = self.get_text().strip()
        if not text:
            return None
        return TreeParser().parse_report(text)

    def parse_summary(self) -> str:
        """当前输入的一行解析摘要（供测试/状态栏复用）。"""
        report = self.parse_report()
        return self._status_text(report) if report else ""

    @staticmethod
    def _status_text(report: ParseReport) -> str:
        label = _SOURCE_LABEL[report.source]
        if report.is_flat:
            parts = [f"○ {label} · not decomposed", "press D after submit to let AI split it"]
        else:
            parts = [f"◆ {label} · {report.summary()}", "Ctrl+Enter preview plan"]
        for warning in report.warnings[:1]:
            parts.append(f"⚠ {warning}")
        return "　·　".join(parts)

    def _refresh_status(self) -> None:
        try:
            status = self.query_one("#parse-status", Static)
        except Exception:
            return
        report = self.parse_report()
        status.update(self._status_text(report) if report else "")
        if report is not None and report.warnings:
            status.add_class("warn")
        else:
            status.remove_class("warn")

    def action_submit(self) -> None:
        self.app.action_submit_task()

    def on_key(self, event) -> None:
        """Intercept ctrl+enter even when TextArea consumes keys."""
        if event.key == "ctrl+enter":
            event.stop()
            event.prevent_default()
            self.action_submit()
