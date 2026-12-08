"""NODE INSPECTOR 面板（参考 ``renderInspectorPane``）。

```
MODEL                         kimi-k1.1
STATE                   running / tool.call
ELAPSED                          00:08:36
TOKENS                    ~18.4k ↑ ~6.8k
COST                              $0.184
WORKDIR                      ~/ai-harness
──────────────────────────────────────────────
CONTEXT WINDOW                        48%
████████████░░░░░░░░░░░░░
62.4k used / 128k total
──────────────────────────────────────────────
EVENT STREAM
14:31:38  ■ tool.result
```

token 为估算值（4 字符 ≈ 1 token），以 ``~`` 标注；费用仅在配置单价时显示。
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ..logs import LogEntry
from ..render import fit, key_value, left_right, pad, progress, rule
from ..metrics import compact_number, format_clock
from ..themes import get_palette


class InspectorView(Widget):
    """选中节点的详情 + 上下文预算 + 事件流。"""

    can_focus = True

    DEFAULT_CSS = """
    InspectorView {
        height: 1fr;
        border: solid $border;
        padding: 0 1;
        overflow-y: hidden;
    }
    InspectorView:focus {
        border: solid $primary;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._model = "inherit"
        self._state = "—"
        self._state_detail = ""
        self._elapsed = 0.0
        self._tokens_in = 0
        self._tokens_out = 0
        self._cost: float | None = None
        self._workdir = ""
        self._context_used = 0
        self._context_limit = 0
        self._events: list[LogEntry] = []

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="inspector-content")

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def set_node(
        self,
        *,
        model: str | None = None,
        status: str | None = None,
        state_detail: str | None = None,
        elapsed: float | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost: float | None = None,
        workdir: str | None = None,
    ) -> None:
        if model is not None:
            self._model = model
        if status is not None:
            self._state = status
        if state_detail is not None:
            self._state_detail = state_detail
        if elapsed is not None:
            self._elapsed = elapsed
        if tokens_in is not None:
            self._tokens_in = tokens_in
        if tokens_out is not None:
            self._tokens_out = tokens_out
        if cost is not None:
            self._cost = cost
        if workdir is not None:
            self._workdir = workdir
        self._refresh()

    def set_context(self, used: int, limit: int) -> None:
        self._context_used = used
        self._context_limit = limit
        self._refresh()

    def set_events(self, entries: list[LogEntry]) -> None:
        """事件流（最新在前）。"""
        self._events = entries
        self._refresh()

    def set_title(self, title: str, subtitle: str = "LIVE") -> None:
        try:
            self.border_title = title
            self.border_subtitle = subtitle
        except Exception:
            pass

    def get_text(self) -> str:
        return str(self._build())

    # ------------------------------------------------------------------
    # 渲染
    # ------------------------------------------------------------------

    def _width(self) -> int:
        try:
            return max(18, self.size.width - 2)
        except Exception:
            return 32

    def _height(self) -> int:
        try:
            return self.size.height - 2
        except Exception:
            return 0

    def _refresh(self) -> None:
        try:
            self.query_one("#inspector-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self) -> Text:
        p = self._palette()
        width = self._width()
        height = self._height()
        out = Text(no_wrap=True, overflow="ignore")

        state_value = self._state
        if self._state_detail:
            state_value = f"{self._state} / {self._state_detail}"
        cost_value = f"${self._cost:.3f}" if self._cost is not None else "—"
        fields = [
            ("MODEL", self._model, p.text),
            ("STATE", state_value, p.status(self._state)),
            ("ELAPSED", format_clock(self._elapsed), p.text),
            (
                "TOKENS",
                f"~{compact_number(self._tokens_in)} ↑ ~{compact_number(self._tokens_out)}",
                p.text,
            ),
            ("COST", cost_value, p.text),
            ("WORKDIR", self._workdir or "—", p.text),
        ]
        spacing = 2 if height >= 26 else 1
        for index, (key, value, style) in enumerate(fields):
            if index:
                out.append("\n" * spacing)
            out.append_text(key_value(width, key, value, p.dim, style))

        if self._context_limit:
            out.append("\n")
            out.append_text(rule(width, p.dim))
            out.append("\n")
            ratio = self._context_used / self._context_limit
            header = Text()
            header.append(fit("CONTEXT WINDOW", max(4, width - 6)), style=p.dim)
            right = Text()
            right.append(f"{round(ratio * 100)}%", style=p.text)
            out.append_text(left_right(width, header, right))
            out.append("\n")
            out.append_text(progress(width, ratio, p.primary, p.border))
            out.append("\n")
            out.append(
                fit(
                    f"{compact_number(self._context_used)} used / "
                    f"{compact_number(self._context_limit)} total",
                    width,
                ),
                style=p.dim,
            )

        if self._events:
            out.append("\n")
            out.append_text(rule(width, p.dim))
            out.append("\n")
            out.append("EVENT STREAM", style=f"{p.primary} bold")
            out.append("\n")
            for entry in self._events:
                line = Text()
                line.append(entry.timestamp, style=p.dim)
                line.append("  ")
                line.append("■", style=p.level(entry.level))
                line.append(" ")
                line.append(fit(entry.event_name(), max(4, width - 13)), style=p.text)
                out.append_text(pad(line, width))
                out.append("\n")
            # 去掉末尾换行
            out.right_crop(1)
        return out
