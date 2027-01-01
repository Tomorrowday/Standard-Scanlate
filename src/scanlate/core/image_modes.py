"""Определение цветности и сохранение раскладки каналов страниц."""
from __future__ import annotations

from io import BytesIO

import numpy as np
from PIL import Image

# Среднеквадратичное расхождение RGB-каналов, ниже которого страница считается
# чёрно-белой. Отсекает цветной шум/субпиксельные артефакты, но сохраняет
# преимущественно чёрно-белые страницы с цветным логотипом или вставкой.
COLOR_THRESHOLD = 1.0

_GRAYSCALE_MODES = {"1", "L", "LA", "I", "F", "I;16", "I;16B", "I;16L"}


def image_has_color(image: Image.Image, *, threshold: float = COLOR_THRESHOLD) -> bool:
    """True, если на странице есть заметный цвет (а не только серый шум)."""
    if (image.mode or "").upper() in _GRAYSCALE_MODES:
        return False
    rgb = image.convert("RGB")
    arr = np.asarray(rgb, dtype=np.int16)
    if arr.size == 0:
        return False
    spread = arr.max(axis=2) - arr.min(axis=2)
    if not spread.size:
        return False
    rms = float(np.sqrt(np.mean(spread.astype(np.float64) ** 2)))
    return rms >= threshold


def normalize_page_png(data: bytes) -> bytes:
    """Ужимает непрозрачные серые RGBA/RGB PNG до 8-битного grayscale PNG.

    Цветные страницы (включая RGBA) и страницы с настоящей прозрачностью
    возвращаются без изменений.
    """
    image = Image.open(BytesIO(data))
    with image:
        image.load()
        if image.mode not in ("RGB", "RGBA"):
            return data
        if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
            return data
        if image_has_color(image):
            return data
        result = BytesIO()
        image.convert("L").save(result, format="PNG")
        return result.getvalue()
