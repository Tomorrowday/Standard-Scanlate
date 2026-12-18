from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

from scanlate.tracker.downloaders.utils import (
    detect_image_extension,
    pocket_scramble_order,
    unscramble_baku_image,
    unscramble_pocket_image,
)

pytestmark = pytest.mark.unit


def test_unscramble_baku_image_restores_tiles():
    width = height = 64
    solved = Image.new("RGB", (width, height))
    cell = 16
    for index in range(16):
        color = (index * 16, 255 - index * 16, (index * 37) % 256)
        x = (index % 4) * cell
        y = (index // 4) * cell
        solved.paste(color, (x, y, x + cell, y + cell))

    # Транспонирование 4×4 — то же преобразование, которым сервер перемешивает плитки.
    scrambled = solved.copy()
    for index in range(16):
        sx = (index % 4) * cell
        sy = (index // 4) * cell
        dest = (index % 4) * 4 + (index // 4)
        dx = (dest % 4) * cell
        dy = (dest // 4) * cell
        scrambled.paste(solved.crop((sx, sy, sx + cell, sy + cell)), (dx, dy))

    buffer = BytesIO()
    scrambled.save(buffer, format="JPEG", quality=100)
    fixed = unscramble_baku_image(buffer.getvalue())
    assert detect_image_extension(fixed) == "jpg"
    result = Image.open(BytesIO(fixed)).convert("RGB")
    for index in range(16):
        x = (index % 4) * cell + cell // 2
        y = (index // 4) * cell + cell // 2
        expected = solved.getpixel((x, y))
        actual = result.getpixel((x, y))
        assert all(abs(a - b) <= 12 for a, b in zip(expected, actual))


def test_pocket_scramble_order_matches_reader_wasm():
    assert pocket_scramble_order("l0s7s7vva", 3202, 435007) == [
        10, 13, 2, 0,
        7, 14, 4, 1,
        5, 11, 6, 8,
        12, 15, 9, 3,
    ]
    assert pocket_scramble_order("l0s7s7vva", 3202, 435008) == [
        7, 9, 6, 14,
        0, 12, 11, 2,
        3, 13, 1, 15,
        5, 10, 4, 8,
    ]
    assert pocket_scramble_order("l0s7s7vva", 3203, 435007) is None


def test_unscramble_pocket_image_restores_tiles():
    width = height = 64
    cell = 16
    solved = Image.new("RGB", (width, height))
    for index in range(16):
        color = (index * 16, 255 - index * 16, (index * 37) % 256)
        x = (index % 4) * cell
        y = (index // 4) * cell
        solved.paste(color, (x, y, x + cell, y + cell))

    order = pocket_scramble_order("l0s7s7vva", 3202, 435007)
    scrambled = solved.copy()
    for destination, source_index in enumerate(order):
        sx = (destination % 4) * cell
        sy = (destination // 4) * cell
        dx = (source_index % 4) * cell
        dy = (source_index // 4) * cell
        scrambled.paste(solved.crop((sx, sy, sx + cell, sy + cell)), (dx, dy))

    buffer = BytesIO()
    scrambled.save(buffer, format="JPEG", quality=100)
    fixed = unscramble_pocket_image(buffer.getvalue(), "l0s7s7vva", 3202, 435007)
    assert detect_image_extension(fixed) == "jpg"
    result = Image.open(BytesIO(fixed)).convert("RGB")
    for index in range(16):
        x = (index % 4) * cell + cell // 2
        y = (index // 4) * cell + cell // 2
        expected = solved.getpixel((x, y))
        actual = result.getpixel((x, y))
        assert all(abs(a - b) <= 12 for a, b in zip(expected, actual))


def test_unscramble_pocket_image_keeps_data_for_unknown_seed_char():
    image = Image.new("RGB", (64, 64), (10, 20, 30))
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    original = buffer.getvalue()
    assert unscramble_pocket_image(original, "l0s7s7vvb", 3202, 435007) == original
