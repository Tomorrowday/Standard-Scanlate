# services/page_service_ops/free_text_reshape.py
# Чистая геометрия авто-переориентации Free-Text (класс 2) после появления перевода.
# Все расчёты идут в пикселях изображения, чтобы пропорция не искажалась на
# вытянутых страницах манги; наружу возвращаются нормализованные координаты.

import math
from typing import Optional, Tuple

from PIL import Image

# Целевое соотношение ширина / высота по умолчанию (3:2).
DEFAULT_FREE_TEXT_ASPECT_RATIO = 1.5
MIN_FREE_TEXT_ASPECT_RATIO = 1.0
MAX_FREE_TEXT_ASPECT_RATIO = 3.0


def clamp_free_text_aspect_ratio(value: Optional[float]) -> float:
    """Клампит целевое соотношение сторон в допустимый диапазон [1.0 .. 3.0]."""
    try:
        ratio = float(value) if value is not None else DEFAULT_FREE_TEXT_ASPECT_RATIO
    except (TypeError, ValueError):
        ratio = DEFAULT_FREE_TEXT_ASPECT_RATIO
    return min(MAX_FREE_TEXT_ASPECT_RATIO, max(MIN_FREE_TEXT_ASPECT_RATIO, ratio))


def get_image_size_fast(file_path: str) -> Optional[Tuple[int, int]]:
    """Читает размеры изображения из заголовка файла без декодирования пикселей."""
    if not file_path:
        return None
    try:
        with Image.open(file_path) as img:
            width, height = img.size
    except Exception:
        return None
    if width <= 0 or height <= 0:
        return None
    return int(width), int(height)


def _clamp(value: float, low: float, high: float) -> float:
    return min(high, max(low, value))


def reshape_free_text_box(
    x: float,
    y: float,
    width: float,
    height: float,
    img_w: int,
    img_h: int,
    target_ratio: float = DEFAULT_FREE_TEXT_ASPECT_RATIO,
) -> Optional[Tuple[float, float, float, float]]:
    """
    Пересчитывает вытянутую вертикальную рамку в горизонтальную с сохранением
    площади и центра. Возвращает (x, y, width, height) в нормализованных долях
    страницы или None, если рамку трогать не нужно (уже горизонтальная/квадратная).
    """
    if img_w <= 0 or img_h <= 0:
        return None

    bw = float(width) * float(img_w)
    bh = float(height) * float(img_h)
    if bw <= 0 or bh <= 0:
        return None
    if (bw / bh) >= 1.0:
        return None

    ratio = clamp_free_text_aspect_ratio(target_ratio)

    cx = (float(x) + float(width) / 2.0) * float(img_w)
    cy = (float(y) + float(height) / 2.0) * float(img_h)
    area = bw * bh

    new_bw = math.sqrt(area * ratio)
    new_bh = math.sqrt(area / ratio)

    # Предохранители от слишком мелких или гигантских рамок.
    max_bw = float(img_w) * 0.48
    max_bh = float(img_h) * 0.45
    if new_bw > max_bw:
        new_bw = max_bw
        new_bh = min(max_bh, area / new_bw)
    new_bw = max(min(64.0, float(img_w)), min(max_bw, new_bw))
    new_bh = max(min(36.0, float(img_h)), min(max_bh, new_bh))

    new_w = min(1.0, new_bw / float(img_w))
    new_h = min(1.0, new_bh / float(img_h))
    new_x = _clamp(cx / float(img_w) - new_w / 2.0, 0.0, max(0.0, 1.0 - new_w))
    new_y = _clamp(cy / float(img_h) - new_h / 2.0, 0.0, max(0.0, 1.0 - new_h))

    return new_x, new_y, new_w, new_h
