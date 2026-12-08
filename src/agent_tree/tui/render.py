"""行级渲染工具 —— 参考 ``src/ui/widgets.ts`` + ``CellBuffer`` 的 Textual/Rich 等价物。

所有组件只产出 ``rich.text.Text``，不直接操作终端；裁剪、填充、进度条、
键值对齐都在这里统一处理，保证各面板的列严格对齐。
"""

from __future__ import annotations

from rich.cells import cell_len
from rich.text import Text


def fit(text: str, width: int, ellipsis: str = "…") -> str:
    """按显示宽度裁剪（宽字符安全）。"""
    if width <= 0:
        return ""
    if cell_len(text) <= width:
        return text
    out = Text(text)
    out.truncate(max(0, width - cell_len(ellipsis)), overflow="crop")
    return out.plain + ellipsis


def pad(text: Text, width: int, style: str | None = None) -> Text:
    """右侧补空格到指定宽度（用于整行底色）。"""
    gap = width - text.cell_len
    if gap > 0:
        text.append(" " * gap, style=style or "")
    return text


def row(text: Text, width: int, background: str | None = None) -> Text:
    """一行：裁剪到宽度并铺满底色。"""
    if text.cell_len > width:
        text.truncate(width, overflow="crop")
    return pad(text, width, style=f"on {background}" if background else None)


def rule(width: int, style: str, char: str = "─") -> Text:
    return Text(char * max(0, width), style=style)


def progress(width: int, ratio: float, fill: str, rest: str) -> Text:
    """方块进度条：``████░░░░``（参考 progressBar）。"""
    width = max(0, width)
    clamped = max(0.0, min(1.0, ratio))
    filled = round(width * clamped)
    out = Text()
    if filled:
        out.append("█" * filled, style=fill)
    if width - filled:
        out.append("░" * (width - filled), style=rest)
    return out


def key_value(
    width: int,
    key: str,
    value: str,
    key_style: str,
    value_style: str,
    key_width: int = 12,
) -> Text:
    """左键右值对齐（参考 keyValue）；值过长时裁剪，键与值之间至少留一格。"""
    key_width = min(key_width, max(1, width - 2))
    value_width = max(0, width - key_width - 1)
    rendered = fit(value, value_width)
    out = Text()
    out.append(fit(key, key_width), style=key_style)
    gap = width - key_width - cell_len(rendered)
    if gap > 0:
        out.append(" " * gap)
    out.append(rendered, style=value_style)
    return out


def left_right(
    width: int,
    left: Text,
    right: Text,
    background: str | None = None,
) -> Text:
    """左块 + 右块对齐到同一行。"""
    out = Text()
    left_width = left.cell_len
    right_width = right.cell_len
    if left_width + right_width > width:
        left.truncate(max(0, width - right_width), overflow="crop")
        left_width = left.cell_len
    out.append_text(left)
    gap = width - left_width - right_width
    if gap > 0:
        out.append(" " * gap, style=f"on {background}" if background else "")
    if right_width and right_width <= width:
        out.append_text(right)
    return out


def center(text: str, width: int) -> int:
    """返回居中起始 x。"""
    return max(0, (width - cell_len(text)) // 2)


def three_column(
    width: int,
    left: Text,
    middle: str,
    middle_style: str,
    right: Text,
    background: str | None = None,
) -> Text:
    """左块 + 居中文本 + 右块；空间不足时自动丢弃中间文本。"""
    lw, rw = left.cell_len, right.cell_len
    mw = cell_len(middle)
    bg = f"on {background}" if background else ""
    out = Text()
    out.append_text(left)
    if middle and lw + mw + rw + 4 <= width:
        x = max(lw + 2, center(middle, width))
        if x + mw + rw + 1 > width:
            x = max(lw + 2, width - mw - rw - 1)
        out.append(" " * max(0, x - lw), style=bg)
        out.append(middle, style=middle_style)
        out.append(" " * max(0, width - x - mw - rw), style=bg)
    else:
        out.append(" " * max(0, width - lw - rw), style=bg)
    out.append_text(right)
    return out
