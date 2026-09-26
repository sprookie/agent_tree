"""启动 Splash 屏：像素风绿树 logo + 项目信息。

树是项目核心隐喻（树形子代理系统）。logo 用半块字符 ▄▀█
实现双倍垂直分辨率的像素风，分四层绿色模拟光影，配色取自
当前主题的 logo-* 变量（换主题即换树色）。

dismiss 方式：任意键 / 点击 / 计时自动（AUTO_DISMISS_S）。
"""

from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.containers import Middle
from textual.screen import Screen
from textual.widgets import Static

from .. import __version__

AUTO_DISMISS_S = 2.8

# 像素树形状（22 列宽，颜色按行分组引用主题变量 logo-light/main/dark/trunk）
# 行格式：(行文本, 主题变量名)
_TREE: list[tuple[str, str]] = [
    ("        ▄▄██▄▄        ", "logo-light"),
    ("      ▄████████▄      ", "logo-light"),
    ("     ████████████     ", "logo-main"),
    ("    ██▀▀████▀▀██      ", "logo-main"),
    ("     ▀████████▀       ", "logo-dark"),
    ("      ▀██████▀        ", "logo-dark"),
    ("        ▐██▌          ", "logo-trunk"),
    ("        ▐██▌          ", "logo-trunk"),
    ("     ▄▄▄████▄▄▄       ", "logo-dark"),
]

# 星星点缀：(行号, 列, 字符)；闪烁时在两种字符间切换
_STARS: list[tuple[int, int, str, str]] = [
    (0, 5, "✦", "·"),
    (2, 18, "✦", "·"),
    (6, 17, "✦", "·"),
]


class SplashScreen(Screen):
    """启动画面：像素树 logo + 标题 + 版本 + 按键提示。"""

    CSS = """
    SplashScreen {
        background: $background;
        align: center middle;
    }
    #splash-box {
        width: auto;
        height: auto;
        padding: 2 4;
        background: $surface;
        border: round $border-subtle;
    }
    #splash-logo {
        width: auto;
        height: auto;
        content-align: center middle;
    }
    #splash-title {
        width: 100%;
        content-align: center middle;
        text-style: bold;
        color: $primary;
        margin-top: 1;
    }
    #splash-tagline {
        width: 100%;
        content-align: center middle;
        color: $muted;
    }
    #splash-version {
        width: 100%;
        content-align: center middle;
        color: $muted;
        margin-top: 1;
    }
    #splash-hint {
        width: 100%;
        content-align: center middle;
        margin-top: 1;
    }
    """

    def __init__(self) -> None:
        super().__init__()
        self._star_phase = False
        self._hint_phase = False

    def compose(self) -> ComposeResult:
        from textual.containers import Vertical

        with Middle():
            with Vertical(id="splash-box"):
                yield Static(self._render_logo(), id="splash-logo")
                yield Static("─ ◆ agent-tree ◆ ─", id="splash-title")
                yield Static(
                    "multi-level tree-shaped sub-agent system",
                    id="splash-tagline",
                )
                yield Static(f"v{__version__}", id="splash-version")
                yield Static(self._render_hint(), id="splash-hint")

    def on_mount(self) -> None:
        self.set_timer(AUTO_DISMISS_S, self.dismiss)
        self.set_interval(0.45, self._twinkle)

    # ------------------------------------------------------------------
    # Rendering
    # ------------------------------------------------------------------

    def _theme_var(self, name: str, fallback: str) -> str:
        try:
            return self.app.current_theme.variables.get(name, fallback)
        except Exception:
            return fallback

    def _render_logo(self) -> Text:
        lines: list[list[tuple[str, str]]] = []
        for row, (line, var) in enumerate(_TREE):
            color = self._theme_var(var, "green")
            chars: list[tuple[str, str]] = [(ch, color) for ch in line]
            lines.append(chars)
        # 星星覆盖
        star_color = self._theme_var("logo-star", "yellow")
        for row, col, on, off in _STARS:
            ch = off if self._star_phase else on
            style = f"dim {star_color}" if self._star_phase else f"bold {star_color}"
            if 0 <= row < len(lines) and 0 <= col < len(lines[row]):
                lines[row][col] = (ch, style)

        out = Text()
        for i, chars in enumerate(lines):
            for ch, style in chars:
                out.append(ch, style=style)
            if i < len(lines) - 1:
                out.append("\n")
        return out

    def _render_hint(self) -> Text:
        color = self._theme_var("logo-star", "yellow")
        style = "dim" if self._hint_phase else f"bold {color}"
        return Text("press any key to start", style=style)

    def _twinkle(self) -> None:
        self._star_phase = not self._star_phase
        self._hint_phase = not self._hint_phase
        try:
            self.query_one("#splash-logo", Static).update(self._render_logo())
            self.query_one("#splash-hint", Static).update(self._render_hint())
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Dismiss
    # ------------------------------------------------------------------

    def on_key(self) -> None:
        self.dismiss()

    def on_click(self) -> None:
        self.dismiss()
