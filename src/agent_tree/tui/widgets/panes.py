"""标签页附加面板：计划 vs 实际（diff）与原始事件流（trace）。

设计稿有 ``3 diff`` / ``4 trace`` 两个标签；本项目把它们落到真实数据上：

- **diff**：计划预览里的节点 vs 实际执行结果（完成 / 失败 / 未开始 / 计划外派发）；
- **trace**：原始 ``StreamEvent`` 流（类型 + 节点路径 + 摘要），便于排查。
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ...events import (
    DelegationEvent,
    NodeStatusEvent,
    StreamEvent,
    ThinkingEvent,
    TokenEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from ..render import fit, pad, rule
from ..state import Path
from ..themes import get_palette


class DiffView(Widget):
    """计划 vs 实际。"""

    DEFAULT_CSS = """
    DiffView {
        height: 1fr;
        border: solid $border;
        padding: 0 1;
        overflow-y: hidden;
    }
    DiffView:focus { border: solid $primary; }
    """

    def __init__(self) -> None:
        super().__init__()
        self._planned: dict[Path, str] = {}
        self._actual: dict[Path, tuple[str, str, str]] = {}
        self._extra: list[tuple[Path, str]] = []

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="diff-content")

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def set_plan(self, planned: dict[Path, str]) -> None:
        """计划节点（path -> description）。"""
        self._planned = dict(planned)
        self._refresh()

    def set_actual(self, actual: dict[Path, tuple[str, str, str]]) -> None:
        """实际节点：path -> (status, description, error)。"""
        self._actual = dict(actual)
        self._refresh()

    def set_extra(self, extra: list[tuple[Path, str]]) -> None:
        """计划外的派发节点。"""
        self._extra = list(extra)
        self._refresh()

    def get_text(self) -> str:
        return str(self._build())

    def _width(self) -> int:
        try:
            return max(24, self.size.width - 2)
        except Exception:
            return 72

    def _refresh(self) -> None:
        try:
            self.query_one("#diff-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self) -> Text:
        p = self._palette()
        width = self._width()
        out = Text(no_wrap=True, overflow="ignore")
        out.append("PLAN vs ACTUAL", style=f"{p.primary} bold")
        out.append("\n")
        out.append_text(rule(width, p.dim))

        if not self._planned and not self._actual:
            out.append("\n")
            out.append("no plan yet — submit a task to compare plan and execution", style=p.dim)
            return out

        rows: list[tuple[str, str, str]] = []
        for path, description in self._planned.items():
            status, _desc, error = self._actual.get(path, ("pending", description, ""))
            label = f"{_fmt_path(path)}  {description}"
            if status == "done":
                rows.append(("✓ done", label, p.text))
            elif status == "error":
                rows.append(("✗ failed", f"{label}  ← {error}", p.error))
            elif status == "running":
                rows.append(("◷ running", label, p.primary))
            else:
                rows.append(("… planned", label, p.dim))
        for path, description in self._extra:
            rows.append(("+ extra", f"{_fmt_path(path)}  {description}", p.warning))

        for tag, label, style in rows:
            out.append("\n")
            line = Text()
            line.append(f"{tag:<10}", style=style)
            line.append(fit(label, max(6, width - 10)), style=style if style != p.text else p.text)
            out.append_text(pad(line, width))
        return out


def _fmt_path(path: Path) -> str:
    if not path:
        return "root"
    return f"L{len(path)}-{'.'.join(str(i) for i in path)}"


class TraceView(Widget):
    """原始事件流。"""

    DEFAULT_CSS = """
    TraceView {
        height: 1fr;
        border: solid $border;
        padding: 0 1;
        overflow-y: hidden;
    }
    TraceView:focus { border: solid $primary; }
    """

    def __init__(self, capacity: int = 400) -> None:
        super().__init__()
        self._events: list[StreamEvent] = []
        self._capacity = capacity

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="trace-content")

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def add_event(self, event: StreamEvent) -> None:
        self._events.append(event)
        if len(self._events) > self._capacity:
            del self._events[: len(self._events) - self._capacity]
        self._refresh()

    def clear(self) -> None:
        self._events.clear()
        self._refresh()

    def get_text(self) -> str:
        return str(self._build())

    def _width(self) -> int:
        try:
            return max(24, self.size.width - 2)
        except Exception:
            return 72

    def _height(self) -> int:
        try:
            return self.size.height - 2
        except Exception:
            return 0

    def _refresh(self) -> None:
        try:
            self.query_one("#trace-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self) -> Text:
        p = self._palette()
        width = self._width()
        height = self._height()
        out = Text(no_wrap=True, overflow="ignore")
        out.append(f"EVENT TRACE  ({len(self._events)} events)", style=f"{p.primary} bold")
        out.append("\n")
        out.append_text(rule(width, p.dim))
        events = self._events
        if height:
            events = events[-max(1, height - 3) :]
        for event in events:
            kind, summary, style = _describe(event, p)
            out.append("\n")
            line = Text()
            line.append(f"{kind:<14}", style=style)
            line.append(f"{_fmt_path(event.node_path):<10}", style=p.dim)
            line.append(fit(summary, max(6, width - 24)), style=p.text)
            out.append_text(pad(line, width))
        return out


def _describe(event: StreamEvent, p) -> tuple[str, str, str]:
    if isinstance(event, NodeStatusEvent):
        timing = f" · {event.elapsed:.1f}s" if event.elapsed else ""
        return ("node.status", f"{event.status}{timing}", p.status(event.status))
    if isinstance(event, TokenEvent):
        return ("token", event.text.strip()[:60], p.text)
    if isinstance(event, ThinkingEvent):
        return ("thinking", event.text.strip()[:60], p.thinking)
    if isinstance(event, ToolCallEvent):
        return ("tool.call", f"{event.tool_name}({event.args_preview})", p.tool_call)
    if isinstance(event, ToolResultEvent):
        style = p.error if event.is_error else p.text
        return ("tool.result", event.result_preview[:60], style)
    if isinstance(event, DelegationEvent):
        return (
            "delegation",
            f"→ {_fmt_path(event.child_path)}: {event.description}",
            p.delegation,
        )
    return (type(event).__name__, "", p.dim)
