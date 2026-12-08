from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ...events import StreamEvent
from ..logs import LogEntry, LogStore
from ..render import fit, left_right, pad, rule
from ..state import Path
from ..themes import get_palette


class FocusStreamView(Widget):
    """节点输出面板（参考 ``renderOutputPane``）。

    内容结构：

    ```
    TASK / root / researcher                          ● STREAMING
    ────────────────────────────────────────────────────────────────
    14:31:08  [think]  split query into product + architecture
    14:31:11  [tool ]  → web.search("ai agent harness")
    ┌ tool.result / web.search ────────────────────────────── OK ┐
    │ ← 14 results · filtered 6 duplicates                       │
    └ next  synthesize.findings                                  ┘
    FOLLOW OUTPUT · tail -f                        42 lines  ~8.2k tokens
    ```

    数据源是 ``LogStore``（事件 → 带时间戳与级别的日志行），
    作用域为「选中节点 + 其子树」，支持文本过滤。
    """

    can_focus = True

    DEFAULT_CSS = """
    FocusStreamView {
        height: 1fr;
        border: solid $border;
        padding: 0 1;
        overflow-y: hidden;
    }
    FocusStreamView:focus {
        border: solid $primary;
    }
    """

    def __init__(self, logs: LogStore | None = None) -> None:
        super().__init__()
        self._logs = logs or LogStore()
        self._node_path: Path = ()
        self._descendants: set[Path] | None = None
        self._filter: str = ""
        self._title: str = ""
        self._subtitle: str = "OUTPUT  CONTEXT  TOOLS"
        self._task_path: str = ""
        self._status: str = ""
        self._follow: bool = True

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="focus-content")

    def _palette(self):
        """当前主题的渲染样式表（未挂载时回落默认主题）。"""
        return get_palette(getattr(self, "app", None))

    @property
    def logs(self) -> LogStore:
        return self._logs

    # ------------------------------------------------------------------
    # 作用域 / 上下文
    # ------------------------------------------------------------------

    def set_scope(
        self,
        node_path: Path,
        descendants: set[Path] | None = None,
    ) -> None:
        """切换输出作用域（选中节点 + 子树）。"""
        self._node_path = node_path
        self._descendants = descendants
        self._refresh()

    def set_filter(self, needle: str) -> None:
        self._filter = needle
        self._refresh()

    def set_context(
        self,
        *,
        title: str | None = None,
        subtitle: str | None = None,
        task_path: str | None = None,
        status: str | None = None,
        follow: bool | None = None,
    ) -> None:
        """更新面板标题与头部信息（由 app 在选择变化时推送）。"""
        if title is not None:
            self._title = title
            try:
                self.border_title = title
            except Exception:
                pass
        if subtitle is not None:
            self._subtitle = subtitle
            try:
                self.border_subtitle = subtitle
            except Exception:
                pass
        if task_path is not None:
            self._task_path = task_path
        if status is not None:
            self._status = status
        if follow is not None:
            self._follow = follow
        self._refresh()

    # ------------------------------------------------------------------
    # 事件写入（保持旧 API）
    # ------------------------------------------------------------------

    def render_event(self, event: StreamEvent) -> None:
        """把一个事件写入日志并重绘。"""
        self._logs.add_event(event)
        self._refresh()

    def replay_history(self, events: list[StreamEvent]) -> None:
        """用历史事件重建内容（焦点切换 / 测试）。"""
        self.clear()
        for ev in events:
            self._logs.add_event(ev)
        self._refresh()

    def clear(self) -> None:
        self._logs.clear()
        try:
            self.query_one("#focus-content", Static).update(Text(""))
        except Exception:
            pass

    def expand_last_thinking(self) -> None:
        """切换最近一条 thinking 块的展开状态。"""
        self._logs.expand_last_thinking(self._node_path)
        self._refresh()

    def get_text(self) -> str:
        """当前日志正文（不含面板头尾、不做宽度裁剪，测试用）。"""
        p = self._palette()
        out = Text()
        for entry in self._entries():
            for line in self._render_entry(entry, 10_000, p):
                out.append_text(line)
                out.append("\n")
        return "\n".join(row.rstrip() for row in str(out).splitlines()).rstrip("\n")

    # ------------------------------------------------------------------
    # 渲染
    # ------------------------------------------------------------------

    def _width(self) -> int:
        try:
            return max(20, self.size.width - 2)
        except Exception:
            return 72

    def _height(self) -> int:
        try:
            return self.size.height - 2
        except Exception:
            return 0

    def _entries(self) -> list[LogEntry]:
        return self._logs.entries_for(self._node_path, self._descendants, self._filter)

    def _refresh(self) -> None:
        try:
            self.query_one("#focus-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self, *, full: bool = False) -> Text:
        p = self._palette()
        width = self._width()
        height = self._height()
        entries = self._entries()
        out = Text(no_wrap=True, overflow="ignore")

        # ── 头部：TASK / 面包屑 + 状态 ──
        head = Text()
        head.append(fit(f"TASK / {self._task_path}", max(5, width - 16)), style=f"{p.bright} bold")
        right = Text()
        if self._status:
            marker = "● STREAMING" if self._status == "running" else f"● {self._status.upper()}"
            right.append(marker, style=f"{p.status(self._status)} bold")
        out.append_text(left_right(width, head, right))
        out.append("\n")
        out.append_text(rule(width, p.dim))

        card = self._tool_card(entries, width, p) if (full or height >= 18) else None
        footer = self._footer(entries, width, p)

        body_lines: list[Text] = []
        for entry in entries:
            body_lines.extend(self._render_entry(entry, width, p))

        if full or not height:
            for line in body_lines:
                out.append("\n")
                out.append_text(line)
            if card:
                out.append("\n")
                out.append_text(card)
            if footer:
                out.append("\n")
                out.append_text(footer)
            return out

        reserved = 2 + (5 if card else 0) + (1 if footer else 0)
        room = max(1, height - reserved)
        visible = body_lines[-room:]
        for line in visible:
            out.append("\n")
            out.append_text(line)
        if card:
            out.append("\n")
            out.append_text(card)
        if footer:
            out.append("\n")
            out.append_text(footer)
        return out

    def _render_entry(self, entry: LogEntry, width: int, p) -> list[Text]:
        lines: list[Text] = []
        head = Text()
        head.append(entry.timestamp, style=p.dim)
        head.append("  ")
        head.append(f"[{entry.level:<5}]", style=p.level(entry.level))
        head.append("  ")

        if entry.is_thinking:
            marker = "▾" if entry.expanded else "▸"
            head.append(
                f"{marker} thinking · {entry.line_count()} lines",
                style=p.thinking,
            )
            lines.append(pad(head, width))
            if entry.expanded:
                for raw in entry.message.splitlines() or [""]:
                    body = Text()
                    body.append(" " * 19, style=p.dim)
                    body.append(fit(raw, max(4, width - 19)), style=p.thinking)
                    lines.append(pad(body, width))
            return lines

        body_style = p.bright if entry.level == "tool" else p.text
        chunks = entry.message.splitlines() or [""]
        first = Text()
        first.append_text(head)
        first.append(fit(chunks[0], max(4, width - 19)), style=body_style)
        lines.append(pad(first, width))
        for raw in chunks[1:]:
            cont = Text()
            cont.append(" " * 19, style=p.dim)
            cont.append(fit(raw, max(4, width - 19)), style=body_style)
            lines.append(pad(cont, width))
        return lines

    def _tool_card(self, entries: list[LogEntry], width: int, p) -> Text | None:
        """最近一次工具调用 + 结果卡片（参考设计稿的 tool.result 卡）。"""
        index = None
        for i in range(len(entries) - 1, -1, -1):
            if entries[i].level == "tool":
                index = i
                break
        if index is None:
            return None
        call = entries[index]
        result = next(
            (e for e in entries[index + 1 :] if e.message.startswith("←")), None
        )
        nxt = None
        if result is not None:
            after = [e for e in entries[entries.index(result) + 1 :] if not e.is_thinking]
            nxt = after[0] if after else None

        title = f" tool.result / {call.tool_name or 'tool'} "
        status = "ERROR" if (result and result.level == "error") else "OK"
        inner = max(10, width - 2)
        top = Text()
        top.append("┌", style=p.primary)
        top.append(title, style=f"{p.primary} bold")
        fill = inner - len(title) - len(status) - 2
        top.append("─" * max(0, fill), style=p.primary)
        top.append(f" {status} ", style=p.primary if status == "OK" else p.error)
        top.append("┐", style=p.primary)

        out = Text(no_wrap=True, overflow="ignore")
        out.append_text(top)
        out.append("\n")
        body = Text()
        body.append("│ ", style=p.primary)
        body.append(
            fit(result.message if result else "(pending…)", max(4, inner - 2)),
            style=p.text,
        )
        out.append_text(pad(body, width))
        out.append("\n")
        tail = Text()
        tail.append("└ ", style=p.primary)
        tail.append("next  ", style=p.dim)
        tail.append(fit(nxt.message if nxt else "—", max(4, inner - 8)), style=p.bright)
        tail = pad(tail, width - 1)
        tail.append("┘", style=p.primary)
        out.append_text(tail)
        return out

    def _footer(self, entries: list[LogEntry], width: int, p) -> Text | None:
        left = Text()
        left.append(
            "FOLLOW OUTPUT · tail -f" if self._follow else "OUTPUT HELD · paused",
            style=p.dim if self._follow else p.warning,
        )
        right = Text()
        tokens = self._logs.token_total()
        right.append(f"{len(entries)} lines  ~{_compact(tokens)} tokens", style=p.dim)
        return left_right(width, left, right)


def _compact(value: int) -> str:
    if value >= 1000:
        return f"{value / 1000:.1f}k"
    return str(value)
