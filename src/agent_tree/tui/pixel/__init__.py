"""像素树：程序化生成 + 半块渲染（移植自 ``ref_tui`` 的 ``src/pixel/``）。

默认 sprite 来自随包资产 ``assets/agent-tree-128.json``（秒开），
``generate_pixel_tree`` 可按任意 seed/size 重新生成（与资产逐像素一致）。
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .half_block import SpritePlacement, sprite_to_ansi, sprite_to_text
from .sprite import PixelSprite, hex_to_rgb
from .tree_generator import Mulberry32, generate_pixel_tree, hash2

ASSET_PATH = Path(__file__).parent / "assets" / "agent-tree-128.json"


@lru_cache(maxsize=1)
def get_default_sprite() -> PixelSprite:
    """默认 128×128 像素树。

    优先读取随包资产（启动零延迟）；资产缺失时回落到生成器。
    """
    if ASSET_PATH.is_file():
        return PixelSprite.load(ASSET_PATH)
    return generate_pixel_tree(size=128, seed=7331)


__all__ = [
    "ASSET_PATH",
    "PixelSprite",
    "SpritePlacement",
    "hex_to_rgb",
    "generate_pixel_tree",
    "get_default_sprite",
    "hash2",
    "Mulberry32",
    "sprite_to_text",
    "sprite_to_ansi",
]
