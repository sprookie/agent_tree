"""Unicode 半块光栅器 —— 参考 ``src/pixel/half-block.ts``。

一个终端 cell 编码**两个垂直像素**：

- 上 + 下都有：``▀``，fg=上，bg=下
- 仅上有：    ``▀``，fg=上
- 仅下有：    ``▄``，fg=下

缩放只用最近邻（不做抗锯齿），因此边缘保持像素感；不需要任何图片协议。
"""

from __future__ import annotations

from dataclasses import dataclass

from rich.text import Text

from .sprite import PixelSprite


@dataclass(frozen=True)
class SpritePlacement:
    """sprite 在目标 cell 区域中的落位（用于居中与后续排版）。"""

    x_offset: int
    y_offset: int
    width: int
    height: int


def sprite_to_text(
    sprite: PixelSprite,
    cells_width: int,
    cells_height: int,
    *,
    palette: list[str] | None = None,
    background: str | None = None,
) -> tuple[Text, SpritePlacement]:
    """把 sprite 渲染成 Rich Text（每行 ``cells_width`` 以内的半块字符）。

    Args:
        sprite: 索引调色板 sprite。
        cells_width: 可用 cell 宽度。
        cells_height: 可用 cell 高度（1 cell = 2 像素）。
        palette: 覆盖 sprite 自带调色板（用于主题换色）。
        background: 透明像素的底色；``None`` 表示不设底色。

    Returns:
        ``(text, placement)``；``text`` 已关闭自动换行。
    """
    if cells_width <= 0 or cells_height <= 0:
        return Text(""), SpritePlacement(0, 0, 0, 0)

    colors = palette or sprite.palette
    max_pixel_width = cells_width
    max_pixel_height = cells_height * 2
    scale = min(max_pixel_width / sprite.width, max_pixel_height / sprite.height)
    width = max(1, int(sprite.width * scale))
    height = max(2, int(sprite.height * scale / 2) * 2)
    origin_x = (cells_width - width) // 2
    origin_y = (cells_height - height // 2) // 2

    out = Text(no_wrap=True, overflow="ignore")
    for py in range(0, height, 2):
        row: list[tuple[str, str | None, str | None]] = []
        for px in range(width):
            sx = min(sprite.width - 1, int(px / scale))
            sy0 = min(sprite.height - 1, int(py / scale))
            sy1 = min(sprite.height - 1, int((py + 1) / scale))
            top = sprite.get(sx, sy0)
            bottom = sprite.get(sx, sy1)
            top_color = colors[top] if top else None
            bottom_color = colors[bottom] if bottom else None
            if top_color and bottom_color:
                row.append(("▀", top_color, bottom_color))
            elif top_color:
                row.append(("▀", top_color, background))
            elif bottom_color:
                row.append(("▄", bottom_color, background))
            else:
                row.append((" ", None, background))
        # 合并相邻同样式 cell，减少 segment 数量
        for ch, fg, bg in row:
            style = _style(fg, bg)
            out.append(ch, style=style)
        if py + 2 < height:
            out.append("\n")

    return out, SpritePlacement(origin_x, origin_y, width, height // 2)


def _style(fg: str | None, bg: str | None) -> str | None:
    if fg and bg:
        return f"{fg} on {bg}"
    if fg:
        return fg
    if bg:
        return f"on {bg}"
    return None


def sprite_to_ansi(
    sprite: PixelSprite,
    columns: int = 64,
    *,
    palette: list[str] | None = None,
    background: str | None = None,
) -> str:
    """导出纯 ANSI 文本（终端直接可见），用于 CLI 调试与视觉校验。"""
    import io

    from rich.console import Console

    rows = max(1, (columns + 1) // 2)
    text, _ = sprite_to_text(
        sprite, columns, rows, palette=palette, background=background
    )
    buffer = io.StringIO()
    console = Console(file=buffer, force_terminal=True, color_system="truecolor", width=columns)
    console.print(text, end="")
    return buffer.getvalue()
