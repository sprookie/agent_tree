"""High Contrast —— 磷光主题的高对比变体（参考 ``src/theme.ts`` 的 highContrast）。

纯黑背景 + 更亮的边框与正文，用于强光环境或低对比终端。
"""

from __future__ import annotations

from textual.theme import Theme

from .phosphor import PHOSPHOR_TREE_PALETTE

HIGH_CONTRAST_TREE_PALETTE: list[str] = PHOSPHOR_TREE_PALETTE

HIGH_CONTRAST = Theme(
    name="high-contrast",
    primary="#65f57b",
    secondary="#3fb553",
    accent="#e2ffe6",
    warning="#d7c65b",
    error="#e06c60",
    success="#65f57b",
    background="#000000",
    surface="#071009",
    panel="#000000",
    boost="#164922",
    foreground="#d2e7d5",
    dark=True,
    variables={
        "muted": "#8ba492",
        "bright": "#e2ffe6",
        "selected": "#164922",
        "border": "#3fa75b",
        "raised": "#071009",
        "running": "#65f57b",
        "delegation": "#65f57b",
        "focus-marker": "#e2ffe6",
        "tool-call": "#e2ffe6",
        "thinking": "#8ba492",
        "label-tree": "#65f57b",
        "label-focus": "#65f57b",
        "label-report": "#65f57b",
        "label-input": "#e2ffe6",
        "border-subtle": "#3fa75b",
        "logo-light": "#e2ffe6",
        "logo-main": "#65f57b",
        "logo-dark": "#3fa75b",
        "logo-trunk": "#1c5b2d",
        "logo-star": "#e2ffe6",
    },
)
