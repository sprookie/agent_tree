"""程序化像素树生成器 —— 参考实现 ``src/pixel/tree-generator.ts`` 的 Python 移植。

保持与参考**逐像素一致**（相同 seed → 相同像素），因此：

- 随机性只用确定性 PRNG（mulberry32 + hash2），不使用 ``random`` 模块；
- 所有 32 位整数运算按 JS ``Math.imul`` / ``^`` / ``>>>`` 语义实现；
- 浮点运算顺序与参考保持一致（不重排、不做"等价化简"）。

图层顺序：树冠密度场 → 叶片孔洞 → 量化光照 → 骨架树皮 → 散点叶尖 → 地面线。
无栅格素材、无抗锯齿：每个输出像素都是一个有意的调色板索引。
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..themes.phosphor import PHOSPHOR_TREE_PALETTE
from .sprite import PixelSprite

_M32 = 0xFFFFFFFF


def _imul(a: int, b: int) -> int:
    """JS ``Math.imul``：32 位环绕乘法（这里统一按 uint32 位型处理）。"""
    return (a * b) & _M32


def hash2(x: int, y: int, seed: int) -> float:
    """像素级散列，返回 [0, 1]。"""
    h = (_imul(x, 0x1F123BB5) ^ _imul(y, 0x5F356495) ^ seed) & _M32
    h = _imul(h ^ (h >> 15), 0x2C1B3C6D)
    h = _imul(h ^ (h >> 12), 0x297A2D39)
    return ((h ^ (h >> 15)) & _M32) / 4294967295


class Mulberry32:
    """确定性 PRNG（mulberry32）。"""

    def __init__(self, seed: int) -> None:
        self.state = seed & _M32

    def __call__(self) -> float:
        self.state = (self.state + 0x6D2B79F5) & _M32
        state = self.state
        # 注意：第二参数是 ``1 | state``（置最低位），与常见 mulberry32 变体一致
        t = _imul(state ^ (state >> 15), state | 1)
        t = ((t + _imul(t ^ (t >> 7), 61 | t)) ^ t) & _M32
        return ((t ^ (t >> 14)) & _M32) / 4294967296


def _smooth(t: float) -> float:
    return t * t * (3 - 2 * t)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _js_round(value: float) -> float:
    """JS ``Math.round`` 语义（.5 向 +∞ 取整）。"""
    return math.floor(value + 0.5)


def _value_noise(x: float, y: float, seed: int) -> float:
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = _smooth(x - ix), _smooth(y - iy)
    a = _lerp(hash2(ix, iy, seed), hash2(ix + 1, iy, seed), fx)
    b = _lerp(hash2(ix, iy + 1, seed), hash2(ix + 1, iy + 1, seed), fx)
    return _lerp(a, b, fy)


def _fbm(x: float, y: float, seed: int) -> float:
    return (
        _value_noise(x, y, seed) * 0.57
        + _value_noise(x * 2.03, y * 2.03, seed + 17) * 0.29
        + _value_noise(x * 4.07, y * 4.07, seed + 71) * 0.14
    )


@dataclass
class _Point:
    x: float
    y: float


@dataclass
class _Segment:
    a: _Point
    b: _Point
    start_width: float
    end_width: float
    depth: int


@dataclass
class _Lobe:
    x: float
    y: float
    rx: float
    ry: float


def _distance_to_segment(px: float, py: float, segment: _Segment) -> tuple[float, float]:
    vx = segment.b.x - segment.a.x
    vy = segment.b.y - segment.a.y
    length2 = vx * vx + vy * vy or 1
    t = _clamp(((px - segment.a.x) * vx + (py - segment.a.y) * vy) / length2, 0, 1)
    x = segment.a.x + vx * t
    y = segment.a.y + vy * t
    return math.hypot(px - x, py - y), t


def _raster_bark(sprite: PixelSprite, segment: _Segment, scale: float, seed: int) -> None:
    s = _Segment(
        a=_Point(segment.a.x * scale, segment.a.y * scale),
        b=_Point(segment.b.x * scale, segment.b.y * scale),
        start_width=segment.start_width,
        end_width=segment.end_width,
        depth=segment.depth,
    )
    max_width = max(segment.start_width, segment.end_width) * scale
    min_x = math.floor(min(s.a.x, s.b.x) - max_width)
    max_x = math.ceil(max(s.a.x, s.b.x) + max_width)
    min_y = math.floor(min(s.a.y, s.b.y) - max_width)
    max_y = math.ceil(max(s.a.y, s.b.y) + max_width)
    for y in range(min_y, max_y + 1):
        for x in range(min_x, max_x + 1):
            distance, t = _distance_to_segment(x + 0.5, y + 0.5, s)
            width = _lerp(segment.start_width, segment.end_width, t) * scale
            if distance > max(0.52, width * 0.5):
                continue
            # 量化树皮：右侧暗边、中段主体、左上一像素高光
            light_side = (x / scale - 64) * -0.015 + (y / scale - 64) * -0.01
            grain = hash2(x, y, seed + segment.depth * 97)
            color = 2 if grain > 0.82 else 3
            if distance > width * 0.36:
                color = 2
            if distance < max(0.65, width * 0.18) and light_side + grain * 0.35 > 0.27:
                color = 4
            sprite.set(x, y, color)


def _make_skeleton(random) -> tuple[list[_Segment], list[_Point]]:
    segments: list[_Segment] = []
    tips: list[_Point] = []

    def add(a: _Point, b: _Point, w0: float, w1: float, depth: int) -> None:
        segments.append(_Segment(a, b, w0, w1, depth))

    # 主干刻意不完全垂直，避免通用剪贴画观感
    trunk = [
        _Point(64, 116),
        _Point(63, 99),
        _Point(65, 82),
        _Point(62, 65),
        _Point(63, 52),
    ]
    for i in range(len(trunk) - 1):
        add(trunk[i], trunk[i + 1], 7 - i * 1.15, 5.8 - i * 1.1, 8 - i)

    def grow(start: _Point, angle: float, length: float, width: float, depth: int) -> None:
        bend = (random() - 0.5) * 0.12
        mid = _Point(
            start.x + math.cos(angle + bend) * length * 0.52,
            start.y + math.sin(angle + bend) * length * 0.52,
        )
        end = _Point(
            start.x + math.cos(angle) * length,
            start.y + math.sin(angle) * length,
        )
        add(start, mid, width, width * 0.78, depth)
        add(mid, end, width * 0.78, width * 0.56, depth)
        if depth <= 0 or length < 4:
            tips.append(end)
            return
        spread = 0.38 + random() * 0.20
        grow(end, angle - spread, length * (0.65 + random() * 0.08), width * 0.66, depth - 1)
        grow(
            end,
            angle + spread * (0.86 + random() * 0.25),
            length * (0.64 + random() * 0.09),
            width * 0.64,
            depth - 1,
        )
        if depth >= 4 and random() > 0.45:
            grow(end, angle + (random() - 0.5) * 0.2, length * 0.61, width * 0.55, depth - 1)

    grow(_Point(63, 61), -math.pi / 2, 18, 4.0, 5)
    grow(_Point(63, 75), -2.30, 25, 4.5, 4)
    grow(_Point(64, 73), -0.84, 26, 4.3, 4)
    grow(_Point(62, 84), -2.55, 19, 3.1, 3)
    grow(_Point(65, 83), -0.60, 19, 3.0, 3)

    # 外露根系与枝条共用同一套锥形段光栅器
    root = _Point(64, 113)
    for x, y, w in [
        (19, 119, 3.4),
        (29, 124, 3.0),
        (48, 121, 2.4),
        (108, 119, 3.4),
        (96, 125, 3.0),
        (79, 122, 2.4),
        (63, 126, 2.0),
    ]:
        add(root, _Point(x, y), w, 0.8, 2)
    return segments, tips


def generate_pixel_tree(
    *,
    size: int = 128,
    seed: int = 7331,
    density: float = 1.0,
    light_direction: int = 1,
    leaf_scatter: float = 1.0,
    palette: list[str] | None = None,
) -> PixelSprite:
    """生成 128×128 参考像素树（默认 seed=7331）。

    Args:
        size: 输出网格边长，整数且在 [32, 512] 内。
        seed: 同 seed 必须产出完全相同的像素。
        density: 0.65–1.35，改变树冠体量而非主干连通性。
        light_direction: -1 右光 / 0 中性 / 1 左上光。
        leaf_scatter: 0–2，轮廓外的一像素叶尖数量。
        palette: 12 项调色板（0 号为透明）；默认取磷光主题树色。
    """
    if not isinstance(size, int) or size < 32 or size > 512:
        raise ValueError("size must be an integer in [32, 512]")
    density = _clamp(density, 0.65, 1.35)
    leaf_scatter = _clamp(leaf_scatter, 0, 2)
    random = Mulberry32(seed)
    scale = size / 128
    sprite = PixelSprite.empty(
        size, size, seed, list(palette or PHOSPHOR_TREE_PALETTE)
    )
    segments, tips = _make_skeleton(random)

    lobes: list[_Lobe] = [
        _Lobe(63, 25, 24, 17),
        _Lobe(39, 34, 23, 20),
        _Lobe(86, 34, 24, 20),
        _Lobe(22, 50, 17, 16),
        _Lobe(105, 49, 17, 17),
        _Lobe(62, 49, 32, 22),
        _Lobe(42, 59, 20, 14),
        _Lobe(83, 58, 21, 15),
    ]
    # 末端细枝反过来影响树冠，让叶片与枝条保持结构关系
    for tip in tips:
        if 12 < tip.y < 69 and 9 < tip.x < 119:
            lobes.append(_Lobe(tip.x, tip.y, 6.5, 5.5))

    field = [0.0] * (size * size)
    holes: list[_Lobe] = [
        _Lobe(35, 50, 7.5, 3.0),
        _Lobe(88, 39, 5.2, 2.8),
        _Lobe(62, 31, 2.4, 5.0),
        _Lobe(73, 59, 5.0, 2.5),
        _Lobe(48, 67, 6.5, 2.7),
        _Lobe(22, 55, 2.6, 3.8),
    ]

    for y in range(size):
        for x in range(size):
            nx = (x + 0.5) / scale
            ny = (y + 0.5) / scale
            nearest = math.inf
            for lobe in lobes:
                rx = lobe.rx * density
                ry = lobe.ry * density
                d = ((nx - lobe.x) / rx) ** 2 + ((ny - lobe.y) / ry) ** 2
                nearest = min(nearest, d)
            coarse = (_fbm(nx / 12, ny / 12, seed) - 0.5) * 0.28
            fine = (hash2(x, y, seed + 991) - 0.5) * 0.13
            shape = nearest + coarse + fine
            for hole in holes:
                hd = ((nx - hole.x) / hole.rx) ** 2 + ((ny - hole.y) / hole.ry) ** 2
                if hd < 1:
                    shape = max(shape, 1.08 - hd * 0.08)
            field[y * size + x] = shape
            if shape >= 1:
                continue

            edge = _clamp(1 - shape, 0, 1)
            leaf_noise = _fbm(nx / 4.2, ny / 4.2, seed + 313)
            upper_left = _clamp((1 - nx / 128) * 0.64 + (1 - ny / 92) * 0.36, 0, 1)
            neutral = 0.52
            if light_direction == 0:
                light = neutral
            elif light_direction == 1:
                light = upper_left
            else:
                light = 1 - upper_left
            value = light * 0.58 + leaf_noise * 0.29 + edge * 0.13
            if value < 0.38:
                color = 5
            elif value < 0.48:
                color = 6
            elif value < 0.61:
                color = 7
            elif value < 0.72:
                color = 8
            elif value < 0.82:
                color = 9
            else:
                color = 10
            # 稀疏的亮单像素读作叶尖，而非平滑渐变
            if edge < 0.14 and hash2(x, y, seed + 811) > 0.81:
                color = min(11, color + 1)
            if leaf_noise > 0.78 and hash2(x, y, seed + 121) > 0.88:
                color = 11
            sprite.pixels[y * size + x] = color

    # 树皮在叶片之后渲染，小尺寸下仍能看清枝条层级
    for segment in segments:
        _raster_bark(sprite, segment, scale, seed)

    # 轮廓外刻意保留孤立像素：叶尖不要求连通
    candidates: list[_Point] = []
    for y in range(2, size - 2):
        for x in range(2, size - 2):
            if sprite.get(x, y) != 0:
                continue
            neighbours = sum(
                1
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))
                if sprite.get(x + dx, y + dy) >= 5
            )
            if (
                neighbours > 0
                and field[y * size + x] < 1.25
                and hash2(x, y, seed + 1777) > 1 - 0.045 * leaf_scatter
            ):
                candidates.append(_Point(x, y))
    for p in candidates:
        sprite.set(p.x, p.y, 9 if hash2(int(p.x), int(p.y), seed) > 0.6 else 6)

    # 稀疏地面线锚定根系，但不成为第二个视觉主体
    x_start = int(_js_round(25 * scale))
    x_end = int(_js_round(105 * scale))
    for x in range(x_start, x_end):
        y = int(_js_round((126 + (1 if hash2(x, 0, seed) > 0.78 else 0)) * scale))
        if sprite.get(x, y) == 0 and hash2(x, y, seed + 41) > 0.47:
            sprite.set(x, y, 2)

    if sprite.count_opaque() < size * size * 0.12:
        raise RuntimeError("tree generation produced an unexpectedly empty sprite")
    return sprite
