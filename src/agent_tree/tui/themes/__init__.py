"""主题注册表与加载入口。

多主题架构：
- 每款主题 = 一个 textual.theme.Theme（tcss 变量）+ 一个 StylePalette（Rich 渲染）。
- `install_theme(app, name)` 注册并应用；`available_themes()` 列出可选主题。
- 新增主题：在同目录创建 `xxx.py` 定义 Theme，并在 THEMES 注册。

widgets 通过 `get_palette(app)` 取当前主题的语义 Rich 样式，
热切换 `app.theme = "xxx"` 后重新渲染即生效。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from textual.theme import Theme

from .forest import FOREST

if TYPE_CHECKING:
    from textual.app import App

# 主题注册表：name -> Theme
THEMES: dict[str, Theme] = {
    FOREST.name: FOREST,
}

DEFAULT_THEME = "forest"


@dataclass(frozen=True)
class StylePalette:
    """widgets 渲染用的语义 Rich 样式（由 Theme 派生，不写死 hex）。"""

    status_pending: str
    status_running: str
    status_done: str
    status_error: str
    focus_marker: str
    delegation: str
    tool_call: str
    tool_result_ok: str
    tool_result_error: str
    thinking: str
    muted: str
    title: str


def _build_palette(theme: Theme) -> StylePalette:
    v = theme.variables
    return StylePalette(
        status_pending=f"{v.get('muted', 'dim')} dim",
        status_running=theme.secondary or v["running"],
        status_done=f"{theme.success} bold",
        status_error=f"{theme.error} bold",
        focus_marker=f"{v['focus-marker']} bold",
        delegation=f"{v['delegation']} bold",
        tool_call=f"{v['tool-call']} bold",
        tool_result_ok=f"{v.get('muted', '')} dim",
        tool_result_error=theme.error or "red",
        thinking=f"{v['thinking']} italic",
        muted=f"{v.get('muted', '')} dim",
        title=f"{theme.foreground} bold",
    )


# 预构建（每主题一次）
_PALETTES: dict[str, StylePalette] = {
    name: _build_palette(theme) for name, theme in THEMES.items()
}


def available_themes() -> list[str]:
    """列出所有可加载的主题名。"""
    return sorted(THEMES)


def get_theme(name: str) -> Theme:
    """按名取 Theme，未知名字抛 KeyError（调用方需处理）。"""
    if name not in THEMES:
        raise KeyError(
            f"unknown theme {name!r}, available: {', '.join(available_themes())}"
        )
    return THEMES[name]


def install_theme(app: "App", name: str = DEFAULT_THEME) -> None:
    """向 app 注册所有主题并应用指定主题。"""
    theme = get_theme(name)
    for t in THEMES.values():
        app.register_theme(t)
    app.theme = theme.name


def get_palette(app: "App | None") -> StylePalette:
    """取 app 当前主题的渲染 palette；未挂载/未知主题时回落到默认主题。"""
    name = getattr(app, "theme", DEFAULT_THEME) if app is not None else DEFAULT_THEME
    return _PALETTES.get(name, _PALETTES[DEFAULT_THEME])
