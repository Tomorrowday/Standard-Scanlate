from __future__ import annotations

from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from scanlate.tracker.downloaders.utils import (
    detect_image_extension,
    normalize_page_png,
    pocket_scramble_order,
    unscramble_baku_image,
    unscramble_pocket_image,
)
from scanlate.tracker.sources.browser import goto_with_retry, is_transient_navigation_error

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


def test_normalize_page_png_keeps_color_and_rgba_but_shrinks_gray():
    width = height = 64
    gray = Image.new("RGBA", (width, height), (200, 200, 200, 255))
    gray.paste((0, 0, 0, 255), (8, 8, 40, 40))
    gray_buffer = BytesIO()
    gray.save(gray_buffer, format="PNG")
    normalized = normalize_page_png(gray_buffer.getvalue())
    with Image.open(BytesIO(normalized)) as result:
        assert result.mode == "L"
        assert result.size == (width, height)

    # Почти серая страница с небольшим цветным логотипом должна остаться RGBA.
    color = gray.copy()
    color.paste((220, 30, 90, 255), (40, 40, 56, 56))
    color_buffer = BytesIO()
    color.save(color_buffer, format="PNG")
    preserved = normalize_page_png(color_buffer.getvalue())
    with Image.open(BytesIO(preserved)) as result:
        assert result.mode == "RGBA"
        assert result.getpixel((48, 48)) == (220, 30, 90, 255)

    # Слабый цветовой шум (например, антиалиасинг) не делает страницу цветной.
    noisy = np.full((height, width, 4), 255, dtype=np.uint8)
    noisy[10:14, 10:14, 0] = 248
    noisy[10:14, 10:14, 1] = 250
    noisy[10:14, 10:14, 2] = 255
    noisy_buffer = BytesIO()
    Image.fromarray(noisy, mode="RGBA").save(noisy_buffer, format="PNG")
    with Image.open(BytesIO(normalize_page_png(noisy_buffer.getvalue()))) as result:
        assert result.mode == "L"


class _FlakyPage:
    def __init__(self, errors):
        self.errors = list(errors)
        self.calls = 0
        self.waits = []

    def goto(self, url, **kwargs):
        self.calls += 1
        if self.errors:
            raise RuntimeError(self.errors.pop(0))
        return {"url": url, "status": 200}

    def wait_for_timeout(self, ms):
        self.waits.append(ms)


def test_goto_with_retry_recovers_after_network_change():
    page = _FlakyPage(
        [
            "Page.goto: net::ERR_NETWORK_CHANGED at https://example.com",
            "Page.goto: net::ERR_CONNECTION_CLOSED at https://example.com",
        ]
    )
    response = goto_with_retry(page, "https://example.com", delay=0.01)
    assert response["status"] == 200
    assert page.calls == 3


def test_goto_with_retry_does_not_repeat_permanent_errors():
    page = _FlakyPage(["Page.goto: net::ERR_CERT_AUTHORITY_INVALID"])
    with pytest.raises(RuntimeError):
        goto_with_retry(page, "https://example.com", delay=0.01)
    assert page.calls == 1


def test_transient_navigation_error_detection():
    assert is_transient_navigation_error(RuntimeError("net::ERR_NETWORK_CHANGED"))
    assert is_transient_navigation_error(RuntimeError("net::ERR_CONNECTION_CLOSED"))
    assert not is_transient_navigation_error(RuntimeError("net::ERR_CERT_AUTHORITY_INVALID"))
