"""主题注册表与加载入口。

多主题架构：
- 每款主题 = 一个 ``textual.theme.Theme``（tcss 变量）+ 一个 ``StylePalette``（Rich 渲染）
  + 一组像素树调色板（``TREE_PALETTES``）。
- ``install_theme(app, name)`` 注册并应用；``available_themes()`` 列出可选主题。
- 新增主题：在同目录创建 ``xxx.py`` 定义 Theme / 树调色板，并在 ``THEMES`` 注册。

widgets 通过 ``get_palette(app)`` 取当前主题的语义 Rich 样式，
热切换 ``app.theme = "xxx"`` 后重新渲染即生效。

默认主题为 ``phosphor``（磷光生长终端，见 ``ref_tui`` 设计稿）；
``forest`` 为上一代冷灰绿主题，``high-contrast`` 为高对比变体。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from textual.theme import Theme

from .forest import FOREST, FOREST_TREE_PALETTE
from .high_contrast import HIGH_CONTRAST, HIGH_CONTRAST_TREE_PALETTE
from .phosphor import PHOSPHOR, PHOSPHOR_TREE_PALETTE

if TYPE_CHECKING:
    from textual.app import App

# 主题注册表：name -> Theme
THEMES: dict[str, Theme] = {
    PHOSPHOR.name: PHOSPHOR,
    HIGH_CONTRAST.name: HIGH_CONTRAST,
    FOREST.name: FOREST,
}

# 主题名 -> 像素树调色板（12 项，0 号透明）
TREE_PALETTES: dict[str, list[str]] = {
    PHOSPHOR.name: PHOSPHOR_TREE_PALETTE,
    HIGH_CONTRAST.name: HIGH_CONTRAST_TREE_PALETTE,
    FOREST.name: FOREST_TREE_PALETTE,
}

DEFAULT_THEME = PHOSPHOR.name


@dataclass(frozen=True)
class StylePalette:
    """widgets 渲染用的语义 Rich 样式（由 Theme 派生，不写死 hex）。"""

    # ── 基础角色（新设计） ────────────────────────────────────────────
    background: str
    panel: str
    raised: str
    selected: str
    border: str
    dim: str
    text: str
    primary: str
    bright: str
    warning: str
    error: str
    # ── 状态 / 事件角色（兼容旧 widgets） ─────────────────────────────
    status_pending: str
    status_running: str
    status_done: str
    status_error: str
    status_waiting: str
    focus_marker: str
    delegation: str
    tool_call: str
    tool_result_ok: str
    tool_result_error: str
    thinking: str
    muted: str
    title: str

    # ── 语义查询 ─────────────────────────────────────────────────────
    def status(self, status: str) -> str:
        """节点状态 → Rich 样式（参考 statusColor）。"""
        return {
            "running": self.status_running,
            "error": self.status_error,
            "waiting": self.status_waiting,
            "paused": self.status_waiting,
            "done": self.status_done,
            "queued": self.status_pending,
            "pending": self.status_pending,
        }.get(status, self.dim)

    def level(self, level: str) -> str:
        """日志级别 → Rich 样式（参考 levelColor）。"""
        if level == "error":
            return self.error
        if level == "wait":
            return self.warning
        if level in ("think", "tool"):
            return self.primary
        return self.text


def _build_palette(theme: Theme) -> StylePalette:
    v = theme.variables
    dim = v.get("muted", "dim")
    return StylePalette(
        background=theme.background,
        panel=theme.panel or theme.surface,
        raised=v.get("raised", theme.surface),
        selected=v.get("selected", theme.boost),
        border=v.get("border", theme.boost),
        dim=dim,
        text=theme.foreground,
        primary=theme.primary,
        bright=v.get("bright", theme.accent),
        warning=theme.warning,
        error=theme.error,
        status_pending=f"{dim} dim",
        status_running=theme.secondary or v.get("running", theme.primary),
        status_done=theme.foreground,
        status_error=f"{theme.error} bold",
        status_waiting=theme.warning,
        focus_marker=f"{v.get('focus-marker', theme.accent)} bold",
        delegation=f"{v.get('delegation', theme.secondary)} bold",
        tool_call=f"{v.get('tool-call', theme.warning)} bold",
        tool_result_ok=f"{dim} dim",
        tool_result_error=theme.error,
        thinking=f"{v.get('thinking', dim)} italic",
        muted=f"{dim} dim",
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


def get_tree_palette(app: "App | None") -> list[str]:
    """取 app 当前主题的像素树调色板（12 项）。"""
    name = getattr(app, "theme", DEFAULT_THEME) if app is not None else DEFAULT_THEME
    return TREE_PALETTES.get(name, TREE_PALETTES[DEFAULT_THEME])
