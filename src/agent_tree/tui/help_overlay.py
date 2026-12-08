"""帮助浮层（参考 ``renderHelp``）。"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.screen import ModalScreen
from textual.widgets import Static

from .render import fit, pad, rule
from .themes import get_palette

_SECTIONS: list[tuple[str, list[str]]] = [
    (
        "NAVIGATION",
        [
            "  ↑ / k          previous visible node",
            "  ↓ / j          next visible node",
            "  ← / h          parent node",
            "  → / l, SPACE   expand / collapse branch",
            "  TAB / S-TAB    cycle tree → output → inspector",
            "  1-5            switch tab (tree / logs / diff / trace / report)",
        ],
    ),
    (
        "RUNTIME",
        [
            "  ENTER          inspect selected node",
            "  CTRL-P         hold / resume the event stream",
            "  /              enter command mode",
            "  F              filter logs of the selected branch",
            "  ?              toggle this help",
            "  Q              quit",
        ],
    ),
    (
        "TASK",
        [
            "  CTRL-ENTER     preview plan from the task input",
            "  CTRL-I         focus task input",
            "  CTRL-T         focus agent tree",
            "  CTRL-L         clear tree, logs and report",
            "  plan mode      ENTER run · D AI decompose · ESC back to edit",
        ],
    ),
    (
        "COMMANDS",
        [
            "  /attach <node>        /filter <query>       /clear",
            "  /pause | /resume      /focus <pane>         /theme <name>",
            "  /help                 /quit",
            "  bare text             submit a task",
        ],
    ),
]


class HelpScreen(ModalScreen):
    """居中键盘/命令速查浮层。"""

    BINDINGS = [
        Binding("escape", "dismiss_help", "Close"),
        Binding("enter", "dismiss_help", "Close"),
        Binding("q", "dismiss_help", "Close"),
        Binding("question_mark", "dismiss_help", "Close"),
    ]

    DEFAULT_CSS = """
    HelpScreen {
        align: center middle;
        background: $background 60%;
    }
    HelpScreen #help-box {
        width: 78;
        max-width: 96%;
        height: auto;
        border: solid $primary;
        background: $surface;
        padding: 1 2;
    }
    """

    def compose(self) -> ComposeResult:
        yield Static(self._build(), id="help-box")

    def action_dismiss_help(self) -> None:
        self.dismiss()

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def _build(self) -> Text:
        p = self._palette()
        width = 74
        out = Text(no_wrap=True, overflow="ignore")
        out.append("KEYBOARD / COMMANDS", style=f"{p.primary} bold")
        out.append("\n")
        out.append_text(rule(width, p.dim))
        for title, lines in _SECTIONS:
            out.append("\n")
            out.append(title, style=f"{p.primary} bold")
            out.append("\n")
            for line in lines:
                out.append(fit(line, width), style=p.text)
                out.append("\n")
        out.append("\n")
        out.append("ESC closes help or cancels command mode.", style=p.dim)
        return out
