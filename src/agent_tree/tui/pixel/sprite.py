"""PixelSprite —— 索引调色板像素网格。

移植自参考实现 ``src/pixel/sprite.ts``。约定与参考一致：

- ``pixels`` 为 row-major 的调色板索引，**0 永远表示透明**；
- 调色板是 ``#rrggbb`` 字符串列表，长度 12（透明 + 树皮 4 + 叶片 7）；
- 相同 seed 必须生成完全相同的像素，便于回归测试与跨语言对拍。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

RGB = tuple[int, int, int]


def hex_to_rgb(value: str) -> RGB:
    value = value.lstrip("#")
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


@dataclass
class PixelSprite:
    width: int
    height: int
    seed: int
    pixels: bytearray
    palette: list[str] = field(default_factory=list)

    @classmethod
    def empty(cls, width: int, height: int, seed: int, palette: list[str]) -> "PixelSprite":
        return cls(width, height, seed, bytearray(width * height), list(palette))

    def get(self, x: int, y: int) -> int:
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return 0
        return self.pixels[y * self.width + x]

    def set(self, x: int, y: int, value: int) -> None:
        x = round(x)
        y = round(y)
        if x < 0 or y < 0 or x >= self.width or y >= self.height:
            return
        self.pixels[y * self.width + x] = value

    def count_opaque(self) -> int:
        return sum(1 for v in self.pixels if v)

    def with_palette(self, palette: list[str]) -> "PixelSprite":
        if len(palette) < 12:
            raise ValueError("tree palette requires 12 entries: transparent + bark + leaves")
        return PixelSprite(self.width, self.height, self.seed, self.pixels, list(palette))

    # ------------------------------------------------------------------
    # 资产序列化（与参考 ``assets/agent-tree-128.json`` 同格式）
    # ------------------------------------------------------------------

    def to_mapping(self) -> dict:
        return {
            "format": "agent-tree.pixel-sprite.v1",
            "width": self.width,
            "height": self.height,
            "seed": self.seed,
            "encoding": "row-major-palette-indices",
            "palette": list(self.palette),
            "pixels": list(self.pixels),
        }

    @classmethod
    def from_mapping(cls, data: dict) -> "PixelSprite":
        width = int(data["width"])
        height = int(data["height"])
        pixels = bytearray(data["pixels"])
        if len(pixels) != width * height:
            raise ValueError("sprite pixel count does not match width * height")
        return cls(width, height, int(data.get("seed", 0)), pixels, list(data["palette"]))

    @classmethod
    def load(cls, path: Path) -> "PixelSprite":
        return cls.from_mapping(json.loads(path.read_text(encoding="utf-8")))

    def save(self, path: Path) -> None:
        path.write_text(
            json.dumps(self.to_mapping(), separators=(",", ":")), encoding="utf-8"
        )
