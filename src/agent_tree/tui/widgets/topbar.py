"""TopBar —— 顶部品牌栏 + 标签栏（参考 ``renderHeader``）。

布局（与设计稿一致）：

```
                                        (空行)
 >_ agent-tree        ~/path — model — depth 3        LIVE  UTF-8  160×48
 ──────────────────────────────────────────────────────────────────────────
  1 tree   2 logs   3 diff   4 trace     SESSION 7F3A · task · 00:18:42    ■ 3 ACTIVE  □ 0 ERRORS
 ──────────────────────────────────────────────────────────────────────────
```
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from rich.text import Text
from textual.app import ComposeResult
from textual.widget import Widget
from textual.widgets import Static

from ..render import center, fit, row, rule, three_column
from ..themes import get_palette
from ..state import TABS

_TAB_LABELS = {
    "tree": "1 tree",
    "logs": "2 logs",
    "diff": "3 diff",
    "trace": "4 trace",
    "report": "5 report",
}


@dataclass
class TopBarState:
    """顶栏需要展示的事实（由 app 推送）。"""

    tab: str = "tree"
    session_id: str = "----"
    session_label: str = "idle"
    session_seconds: int = 0
    active: int = 0
    errors: int = 0
    paused: bool = False
    model: str = ""
    max_depth: int = 3
    cwd: str = ""
    size: tuple[int, int] = (0, 0)


class TopBar(Widget):
    """两行信息条：品牌/路径/终端状态 + 标签/会话/活跃统计。"""

    DEFAULT_CSS = """
    TopBar {
        height: 5;
        background: $background;
    }
    TopBar #topbar-content {
        height: 5;
        background: $background;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._state = TopBarState()

    def compose(self) -> ComposeResult:
        yield Static("", id="topbar-content")

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def set_state(self, **kwargs) -> None:
        for key, value in kwargs.items():
            if hasattr(self._state, key):
                setattr(self._state, key, value)
        self._refresh()

    @property
    def state(self) -> TopBarState:
        return self._state

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def _width(self) -> int:
        try:
            return max(20, self.size.width)
        except Exception:
            return 80

    def _short_cwd(self) -> str:
        cwd = self._state.cwd or os.getcwd()
        home = os.path.expanduser("~")
        if cwd.startswith(home):
            cwd = "~" + cwd[len(home):]
        parts = [p for p in cwd.split(os.sep) if p]
        if len(parts) > 3:
            cwd = "~/" + "/".join(parts[-3:])
        return cwd or "~"

    def _build(self) -> Text:
        p = self._palette()
        s = self._state
        width = self._width()
        out = Text(no_wrap=True, overflow="ignore")

        # ── row 0：留白（与设计稿的外框留白一致） ──
        out.append_text(row(Text(), width, p.background))
        out.append("\n")

        # ── row 1：品牌 + 路径 + 终端状态 ──
        left = Text()
        left.append(">_", style=f"{p.primary} bold")
        left.append("  ")
        left.append("agent-tree", style=f"{p.bright} bold")
        right = Text()
        status = "PAUSED" if s.paused else "LIVE"
        meta = f"{status}  UTF-8  {s.size[0]}×{s.size[1]}"
        right.append(meta, style=p.warning if s.paused else p.dim)
        middle = f"{self._short_cwd()}  —  {s.model or 'model'}  —  depth {s.max_depth}"
        out.append_text(
            row(
                three_column(width, left, middle, p.dim, right, background=p.raised),
                width,
                p.raised,
            )
        )
        out.append("\n")

        # ── row 2：分隔线 ──
        out.append_text(row(rule(width, p.border), width, p.raised))
        out.append("\n")

        # ── row 3：标签 + 会话 + 活跃/错误 ──
        tabs = Text()
        for index, tab in enumerate(TABS):
            active = tab == s.tab
            if index:
                tabs.append("  ")
            tabs.append(
                f" {_TAB_LABELS[tab]} ",
                style=(
                    f"{p.bright} on {p.selected} bold"
                    if active
                    else f"{p.dim} on {p.background}"
                ),
            )
        right = Text()
        counters = f"■ {s.active} ACTIVE  □ {s.errors} ERRORS"
        right.append(counters, style=f"{p.error if s.errors else p.primary} bold")
        session = f"SESSION {s.session_id}  ·  {fit(s.session_label, 28)}  ·  {_clock(s.session_seconds)}"
        out.append_text(
            row(
                three_column(width, tabs, session, p.text, right, background=p.background),
                width,
                p.background,
            )
        )
        out.append("\n")

        # ── row 4：分隔线 ──
        out.append_text(row(rule(width, p.dim), width, p.background))
        return out

    def _refresh(self) -> None:
        try:
            self.query_one("#topbar-content", Static).update(self._build())
        except Exception:
            pass

    def on_mount(self) -> None:
        self._refresh()

    def on_resize(self, event) -> None:
        self._refresh()


def _clock(seconds: int) -> str:
    return f"{seconds // 60:02d}:{seconds % 60:02d}"
