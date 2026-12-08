"""启动屏（参考 ``renderBoot`` + 设计稿第一屏）。

```
 BOOT IDENTITY / 001
 root:orchestrator  pid 001  /dev/tty.local

        [像素树 sprite]              >_
                                     AGENT TREE
                                     AI HARNESS / MULTI-AGENT RUNTIME
                                     Orchestrate less. Grow more.
                                     ┌ TERMINAL — BOOT ──────────┐
                                     │ $ agent-tree --model ...  │
                                     │ [ok] theme loaded  phosphor│
                                     └───────────────────────────┘
        ROOT / BRANCH / LEAF         ████████░░  4 / 4 checks ready
        one harness. every agent.    Press ENTER to attach session
 ─────────────────────────────────────────────────────────────────────────
 ENTER run   ↑↓ navigate   ? help   q quit              agent-tree v0.1.0 · ready
```
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.screen import Screen
from textual.widgets import Static

from .pixel import get_default_sprite, sprite_to_text
from .render import fit, pad, progress, row, rule
from .themes import get_palette, get_tree_palette


class BootScreen(Screen):
    """品牌启动屏：左侧像素树，右侧启动终端与进度。"""

    DEFAULT_CSS = """
    BootScreen {
        background: $background;
        border: solid $border;
        padding: 0 1;
    }
    BootScreen #boot-content {
        width: 1fr;
        height: 1fr;
        background: $background;
    }
    """

    def __init__(
        self,
        *,
        model: str = "",
        leaf_model: str = "",
        max_depth: int = 3,
        theme_name: str = "phosphor",
        version: str = "0.1.0",
        auto_dismiss: float | None = 2.8,
    ) -> None:
        super().__init__()
        self._model = model
        self._leaf_model = leaf_model
        self._max_depth = max_depth
        self._theme_name = theme_name
        self._version = version
        self._auto_dismiss = auto_dismiss
        self._blink = True

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def compose(self) -> ComposeResult:
        yield Static(self._build(), id="boot-content")

    def on_mount(self) -> None:
        self.set_interval(0.45, self._tick)
        if self._auto_dismiss:
            self.set_timer(self._auto_dismiss, self._auto_close)

    def _tick(self) -> None:
        self._blink = not self._blink
        self._refresh()

    def _auto_close(self) -> None:
        if self.is_active:
            self.dismiss()

    def on_key(self, event) -> None:
        """任意键进入主界面（ctrl+q 等 app 级绑定仍会冒泡）。"""
        if event.key.startswith("ctrl+") or event.key.startswith("shift+"):
            return
        event.stop()
        self.dismiss()

    def on_click(self, event) -> None:
        self.dismiss()

    def on_resize(self, event) -> None:
        self._refresh()

    def _refresh(self) -> None:
        try:
            self.query_one("#boot-content", Static).update(self._build())
        except Exception:
            pass

    # ------------------------------------------------------------------
    # 渲染
    # ------------------------------------------------------------------

    def _palette(self):
        return get_palette(getattr(self, "app", None))

    def _dims(self) -> tuple[int, int]:
        try:
            return max(40, self.size.width - 4), max(16, self.size.height - 3)
        except Exception:
            return 100, 34

    def _checks(self) -> list[tuple[str, str, str]]:
        """启动自检行（真实值，非装饰）。"""
        return [
            ("$ agent-tree --model " + (self._model or "default"), "", "bright"),
            ("[ok] theme loaded", self._theme_name, "text"),
            ("[ok] runtime attached", "local", "text"),
            ("[ok] leaf model", self._leaf_model or "default", "text"),
            ("[ok] planner ready", f"depth {self._max_depth}", "text"),
        ]

    def _build(self) -> Text:
        p = self._palette()
        width, height = self._dims()
        out = Text(no_wrap=True, overflow="ignore")

        out.append("BOOT IDENTITY / 001", style=f"{p.primary} bold")
        out.append("\n")
        out.append("root:orchestrator  pid 001  /dev/tty.local", style=p.dim)
        out.append("\n")

        left_width = max(18, int(width * 0.49))
        right_width = max(20, width - left_width - 3)
        body_height = max(8, height - 6)

        # ── 左列：像素树 + 标题 ──
        sprite_rows_count = max(6, min(22, body_height - 4))
        sprite_text, _ = sprite_to_text(
            get_default_sprite(),
            left_width,
            sprite_rows_count,
            palette=get_tree_palette(getattr(self, "app", None)),
            background=p.background,
        )
        left_rows = sprite_text.split("\n")
        left_rows = [pad(r, left_width, style=f"on {p.background}") for r in left_rows]
        left_rows.append(Text(""))
        caption = Text()
        caption.append("ROOT / BRANCH / LEAF", style=f"{p.primary} bold")
        left_rows.append(_centered(caption, left_width))
        tagline = Text()
        tagline.append("one harness. every agent. fully observable.", style=p.dim)
        left_rows.append(_centered(tagline, left_width))

        # ── 右列：字标 + 启动终端 + 进度 ──
        right_rows: list[Text] = []
        right_rows += [Text("")] * 2
        prompt = Text()
        prompt.append(">_", style=f"{p.primary} bold")
        right_rows.append(prompt)
        right_rows += [Text("")] * 2
        wordmark = Text()
        wordmark.append("AGENT TREE", style=f"{p.bright} bold")
        right_rows.append(wordmark)
        right_rows.append(Text(""))
        sub = Text()
        sub.append(fit("AI HARNESS / MULTI-AGENT RUNTIME", right_width), style=f"{p.primary} bold")
        right_rows.append(sub)
        tag = Text()
        tag.append(fit("Orchestrate less. Grow more.", right_width), style=p.dim)
        right_rows.append(tag)
        right_rows.append(Text(""))
        right_rows += self._console_box(right_width, p)
        right_rows.append(Text(""))
        checks = self._checks()
        ready = len(checks) - 1
        bar = Text()
        bar.append_text(progress(max(8, right_width - 22), ready / max(1, len(checks)), p.primary, p.border))
        bar.append(f"  {ready} / {len(checks)} checks ready", style=p.text)
        right_rows.append(bar)
        hint = Text()
        if self._blink:
            hint.append("Press ENTER to attach session", style=f"{p.bright} bold")
        else:
            hint.append("Press ENTER to attach session", style=f"{p.primary} bold")
        right_rows.append(hint)

        total_rows = max(len(left_rows), len(right_rows))
        for index in range(total_rows):
            left = left_rows[index] if index < len(left_rows) else Text()
            right = right_rows[index] if index < len(right_rows) else Text()
            line = Text()
            line.append_text(pad(left, left_width, style=f"on {p.background}"))
            line.append(" │ ", style=p.dim)
            line.append_text(right)
            out.append("\n")
            out.append_text(pad(line, width, style=f"on {p.background}"))

        # ── 底部状态栏 ──
        out.append("\n")
        out.append_text(rule(width, p.dim))
        out.append("\n")
        keys = Text()
        keys.append(fit("ENTER run   ↑↓ navigate   ? help   q quit", width - 34), style=p.text)
        meta = Text()
        meta.append(f"agent-tree v{self._version} · ready", style=p.dim)
        line = Text()
        line.append_text(keys)
        gap = width - keys.cell_len - meta.cell_len
        if gap > 0:
            line.append(" " * gap, style=f"on {p.background}")
        line.append_text(meta)
        out.append_text(row(line, width, p.background))
        return out

    def _console_box(self, width: int, p) -> list[Text]:
        rows: list[Text] = []
        title = " TERMINAL — BOOT "
        top = Text()
        top.append("┌", style=p.border)
        top.append(title, style=f"{p.border} bold")
        top.append("─" * max(0, width - 2 - len(title)), style=p.border)
        top.append("┐", style=p.border)
        rows.append(top)
        for text, value, color in self._checks():
            body = Text()
            body.append("│ ", style=p.border)
            body.append(fit(text, max(6, width - 4 - len(value) - 2)), style=p.bright if color == "bright" else p.text)
            if value:
                gap = max(1, width - 3 - body.cell_len - len(value))
                body.append(" " * gap, style=f"on {p.panel}")
                body.append(value, style=p.dim)
            rows.append(pad(body, width - 1, style=f"on {p.panel}"))
            rows[-1].append("│", style=p.border)
        cursor = Text()
        cursor.append("│ ", style=p.border)
        cursor.append("█" if self._blink else " ", style=p.primary)
        rows.append(pad(cursor, width - 1, style=f"on {p.panel}"))
        rows[-1].append("│", style=p.border)
        bottom = Text()
        bottom.append("└" + "─" * max(0, width - 2) + "┘", style=p.border)
        rows.append(bottom)
        return rows


def _centered(text: Text, width: int) -> Text:
    gap = max(0, (width - text.cell_len) // 2)
    out = Text()
    out.append(" " * gap, style="")
    out.append_text(text)
    return pad(out, width)
