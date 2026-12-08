"""底部命令栏与状态栏（参考 ``renderCommandAndFooter``）。

命令栏：
```
┌──────────────────────────────────────────────────────────────┐
│ ❯ attach researcher --follow                    NORMAL · / command │
└──────────────────────────────────────────────────────────────┘
```
状态栏：
```
^P hold  ENTER inspect  TAB pane  / command  F filter  ? help  Q quit    main*  UTF-8  LIVE
harness attached · latency 24ms
```
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ..render import fit, left_right, pad, row
from ..themes import get_palette


class CommandBar(Widget):
    """命令输入行；命令模式下由 app 转发按键。"""

    DEFAULT_CSS = """
    CommandBar {
        height: 3;
        border: solid $border;
        background: $surface;
        padding: 0 1;
    }
    CommandBar.command-mode {
        border: solid $primary;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._command = ""
        self._command_mode = False
        self._placeholder = "attach root --follow"

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="command-content")

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def set_state(
        self,
        *,
        command: str | None = None,
        command_mode: bool | None = None,
        placeholder: str | None = None,
    ) -> None:
        if command is not None:
            self._command = command
        if command_mode is not None:
            self._command_mode = command_mode
            self.set_class(command_mode, "command-mode")
        if placeholder is not None:
            self._placeholder = placeholder
        self._refresh()

    def get_text(self) -> str:
        return str(self._build())

    def _width(self) -> int:
        try:
            return max(20, self.size.width - 4)
        except Exception:
            return 72

    def _refresh(self) -> None:
        try:
            self.query_one("#command-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self) -> Text:
        p = self._palette()
        width = self._width()
        left = Text()
        left.append("❯ ", style=f"{p.primary} bold")
        text = self._command if self._command_mode else self._placeholder
        left.append(
            fit(text, max(4, width - 26)),
            style=p.bright if self._command_mode else p.dim,
        )
        if self._command_mode:
            left.append("█", style=p.primary)
        right = Text()
        mode = "COMMAND" if self._command_mode else "NORMAL · / command"
        right.append(mode, style=p.primary if self._command_mode else p.dim)
        return left_right(width, left, right, background=p.raised)


class StatusFooter(Widget):
    """快捷键提示 + 终端状态 + 消息行。"""

    DEFAULT_CSS = """
    StatusFooter {
        height: 2;
        background: $surface;
    }
    StatusFooter #status-content {
        height: 2;
        background: $surface;
    }
    """

    DEFAULT_KEYS = (
        "^P hold  ENTER inspect  TAB pane  / command  F filter  ? help  Q quit"
    )

    def __init__(self) -> None:
        super().__init__()
        self._keys = self.DEFAULT_KEYS
        self._meta = "main*  UTF-8  LIVE"
        self._meta_warning = False
        self._message = ""

    def compose(self) -> ComposeResult:
        yield Static(Text(""), id="status-content")

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def set_keys(self, keys: str) -> None:
        self._keys = keys
        self._refresh()

    def set_meta(self, meta: str, *, warning: bool = False) -> None:
        self._meta = meta
        self._meta_warning = warning
        self._refresh()

    def set_message(self, message: str) -> None:
        self._message = message
        self._refresh()

    def get_text(self) -> str:
        return str(self._build())

    def _width(self) -> int:
        try:
            return max(20, self.size.width)
        except Exception:
            return 80

    def _refresh(self) -> None:
        try:
            self.query_one("#status-content", Static).update(self._build())
        except Exception:
            pass

    def redraw(self) -> None:
        self._refresh()

    def _build(self) -> Text:
        p = self._palette()
        width = self._width()
        left = Text()
        left.append(fit(self._keys, max(8, width - len(self._meta) - 4)), style=p.text)
        right = Text()
        right.append(self._meta, style=p.warning if self._meta_warning else p.primary)
        out = Text(no_wrap=True, overflow="ignore")
        out.append_text(row(left_right(width, left, right, background=p.raised), width, p.raised))
        out.append("\n")
        message = Text()
        message.append(fit(self._message, width), style=p.dim)
        out.append_text(row(message, width, p.raised))
        return out
