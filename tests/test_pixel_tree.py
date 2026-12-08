"""像素树移植测试：与参考实现 bit-exact、可复现、半块渲染。"""
from __future__ import annotations

import hashlib

import pytest

from agent_tree.tui.pixel import (
    ASSET_PATH,
    generate_pixel_tree,
    get_default_sprite,
    sprite_to_ansi,
    sprite_to_text,
)
from agent_tree.tui.pixel.sprite import PixelSprite

# 参考实现 src/pixel/tree-generator.ts（size=128, seed=7331）的产物摘要
REFERENCE_SHA256 = "2168291d2319d29a64f691ff7740d01ca44aa79bc9778605972d663df7fcfc70"


def test_generator_matches_reference_bit_exact():
    sprite = generate_pixel_tree(size=128, seed=7331)
    assert hashlib.sha256(bytes(sprite.pixels)).hexdigest() == REFERENCE_SHA256


def test_shipped_asset_matches_generator():
    assert ASSET_PATH.is_file()
    asset = PixelSprite.load(ASSET_PATH)
    generated = generate_pixel_tree(size=128, seed=7331)
    assert bytes(asset.pixels) == bytes(generated.pixels)
    assert asset.palette == generated.palette


def test_default_sprite_is_cached_and_loaded_from_asset():
    assert get_default_sprite() is get_default_sprite()
    assert get_default_sprite().seed == 7331


def test_same_seed_is_reproducible():
    a = generate_pixel_tree(size=64, seed=42, density=1.1, leaf_scatter=1.3)
    b = generate_pixel_tree(size=64, seed=42, density=1.1, leaf_scatter=1.3)
    assert bytes(a.pixels) == bytes(b.pixels)


def test_different_seed_changes_tree():
    a = generate_pixel_tree(size=64, seed=1)
    b = generate_pixel_tree(size=64, seed=2)
    assert bytes(a.pixels) != bytes(b.pixels)


def test_light_direction_changes_shading():
    left = generate_pixel_tree(size=64, seed=7, light_direction=1)
    right = generate_pixel_tree(size=64, seed=7, light_direction=-1)
    assert bytes(left.pixels) != bytes(right.pixels)


@pytest.mark.parametrize("size", [31, 513, 128.5])
def test_invalid_size_rejected(size):
    with pytest.raises(ValueError):
        generate_pixel_tree(size=size)


def test_sprite_roundtrip_mapping():
    sprite = generate_pixel_tree(size=32, seed=5)
    again = PixelSprite.from_mapping(sprite.to_mapping())
    assert bytes(again.pixels) == bytes(sprite.pixels)
    assert again.palette == sprite.palette


def test_half_block_rows_and_chars():
    sprite = get_default_sprite()
    text, placement = sprite_to_text(sprite, 40, 20, background="#050807")
    assert placement.width == 40
    assert placement.height == 20
    assert str(text).count("\n") + 1 == 20
    assert "▀" in str(text) or "▄" in str(text)


def test_half_block_uses_palette_override():
    sprite = get_default_sprite()
    palette = ["#000000"] + ["#ff0000"] * 11
    text, _ = sprite_to_text(sprite, 20, 10, palette=palette)
    assert "#ff0000" in str(text) or any("#ff0000" in str(s.style) for s in text.spans)


def test_sprite_to_ansi_contains_escape_codes():
    out = sprite_to_ansi(get_default_sprite(), columns=16)
    assert "\x1b[" in out
