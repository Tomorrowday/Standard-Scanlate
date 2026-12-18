# services/detector_ops/angle_estimator.py
# Оценка угла наклона японского текста внутри найденной YOLO-рамки и пересчёт
# плотного повёрнутого прямоугольника (OBB) под этот угол.
#
# Метод — проекционный профиль (мини-Radon) на CPU поверх масок ядер символов.
# Положительный угол = поворот по часовой стрелке (CW) на скане, как принято
# в `rotation` БД/UI и как ожидают OCR (`PIL.Image.rotate`) и клин.

import math
from typing import Optional, Tuple

import cv2
import numpy as np
from scanlate.translator.services.cleaner_ops.brush_unet_mask import predict_text_brush_mask
from scanlate.translator.services.cleaner_ops.stroke_cores import (
    extract_polarity_candidates,
    filter_text_components,
)

# Технический пояс вокруг рамки, чтобы отличать лайнарт фона от букв.
_OUTER_PAD = 6
# Предельный диапазон поиска угла: покрывает и наклон по часовой, и против.
_MAX_ANGLE = 45.0
# Уменьшенный размер маски для проекционного профиля (~2–5 мс на CPU).
_PROFILE_MAX_SIDE = 180
# Жёсткие защиты от «шумового» наклона прямой манги.
_DEADZONE_DEG = 5.0
_MIN_PEAK_VS_ZERO = 1.12
_MIN_PEAK_VS_MEDIAN = 1.18
# Насколько единственный символ должен быть вытянут, чтобы по нему можно было
# доверять углу (одиночный «!», «?», «あ» — слишком компактны).
_MIN_SINGLE_ASPECT = 2.2


def _bright_bubble_core(roi_gray: np.ndarray) -> np.ndarray:
    """Ядра тёмного текста внутри светлого бабла (стенки овала отбрасываются)."""
    h, w = roi_gray.shape[:2]
    dark = (roi_gray < 190).astype(np.uint8) * 255
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(dark, connectivity=8)

    core = np.zeros((h, w), dtype=np.uint8)
    edge_margin = 2
    for lbl in range(1, num_labels):
        x = int(stats[lbl, cv2.CC_STAT_LEFT])
        y = int(stats[lbl, cv2.CC_STAT_TOP])
        cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])

        if area < 4:
            continue

        touches_edge = (
            x <= edge_margin
            or y <= edge_margin
            or (x + cw) >= w - edge_margin
            or (y + ch) >= h - edge_margin
        )
        # Стенка/контур бабла, касающийся края, тянется вдоль заметной доли ROI.
        if touches_edge and (cw > w * 0.45 or ch > h * 0.45):
            continue

        sub = labels[y:y + ch, x:x + cw]
        core[y:y + ch, x:x + cw][sub == lbl] = 255
    return core


def _stroke_core(image_bgr: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> np.ndarray:
    """
    Ядра символов через `stroke_cores.py` на расширенном кропе (+6 px).
    Используется для Free-Text/SFX и для тёмных/инверсных баблов речи/мыслей.
    """
    img_h, img_w = image_bgr.shape[:2]
    roi_h, roi_w = y2 - y1, x2 - x1
    if roi_h < 6 or roi_w < 6:
        return np.zeros((max(1, roi_h), max(1, roi_w)), dtype=np.uint8)

    ext_x1 = max(0, x1 - _OUTER_PAD)
    ext_y1 = max(0, y1 - _OUTER_PAD)
    ext_x2 = min(img_w, x2 + _OUTER_PAD)
    ext_y2 = min(img_h, y2 + _OUTER_PAD)
    pad_left = x1 - ext_x1
    pad_top = y1 - ext_y1

    ext_bgr = image_bgr[ext_y1:ext_y2, ext_x1:ext_x2]
    ext_gray = cv2.cvtColor(ext_bgr, cv2.COLOR_BGR2GRAY)
    roi_gray = ext_gray[pad_top:pad_top + roi_h, pad_left:pad_left + roi_w]

    min_side = min(roi_h, roi_w)
    bh_k = max(9, min(25, int(min_side * 0.18) | 1))
    kernel_sizes = [bh_k, min(41, bh_k * 2 + 1)]

    dark_cand = extract_polarity_candidates(ext_gray, "dark", kernel_sizes)
    dark_core, dark_score = filter_text_components(dark_cand, pad_top, pad_left, roi_h, roi_w)

    light_cand = extract_polarity_candidates(ext_gray, "light", kernel_sizes)
    light_core, light_score = filter_text_components(light_cand, pad_top, pad_left, roi_h, roi_w)

    # Выбор полярности — та же логика, что в stroke_mask.py.
    median_bg = float(np.median(roi_gray))
    if median_bg < 105.0 and light_score >= dark_score * 0.75 and light_score > 0:
        return light_core
    if dark_score >= light_score and dark_score > 0:
        return dark_core
    if light_score > 0:
        return light_core
    return np.zeros((roi_h, roi_w), dtype=np.uint8)


def _significant_components(mask: np.ndarray, min_area: int = 6):
    """Связные компоненты с площадью не меньше min_area как (label, stats)."""
    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    return [
        (lbl, stats[lbl])
        for lbl in range(1, num_labels)
        if int(stats[lbl, cv2.CC_STAT_AREA]) >= min_area
    ]


def _single_component_aspect(mask: np.ndarray) -> float:
    """Аспект max/min единственной компоненты через cv2.minAreaRect."""
    ys, xs = np.nonzero(mask)
    points = np.column_stack([xs, ys]).astype(np.float32)
    if points.shape[0] < 2:
        return 1.0
    (_, _), (rw, rh), _ = cv2.minAreaRect(points)
    lo, hi = min(rw, rh), max(rw, rh)
    if lo <= 0.5:
        return hi / 0.5
    return hi / lo


def _build_profile_canvas(core_mask: np.ndarray) -> Tuple[np.ndarray, Tuple[float, float]]:
    """Уменьшает маску и центрирует её на квадратном холсте под поворот."""
    sh, sw = core_mask.shape[:2]
    longest = max(sh, sw)
    if longest > _PROFILE_MAX_SIDE:
        scale = _PROFILE_MAX_SIDE / float(longest)
        nw = max(1, int(round(sw * scale)))
        nh = max(1, int(round(sh * scale)))
        small = cv2.resize(core_mask, (nw, nh), interpolation=cv2.INTER_AREA)
    else:
        small = core_mask

    small = np.where(small > 30, 255.0, 0.0).astype(np.float32)
    sh, sw = small.shape[:2]
    canvas_size = int(math.ceil(math.hypot(sh, sw))) + 4
    canvas = np.zeros((canvas_size, canvas_size), dtype=np.float32)
    oy = (canvas_size - sh) // 2
    ox = (canvas_size - sw) // 2
    canvas[oy:oy + sh, ox:ox + sw] = small
    center = (canvas_size / 2.0, canvas_size / 2.0)
    return canvas, center


def _projection_score(canvas: np.ndarray, center: Tuple[float, float], angle_deg: float) -> float:
    """Энергия проекций повёрнутой маски: резкий пик при выравнивании строк/столбцов."""
    matrix = cv2.getRotationMatrix2D(center, angle_deg, 1.0)
    rotated = cv2.warpAffine(
        canvas,
        matrix,
        (canvas.shape[1], canvas.shape[0]),
        flags=cv2.INTER_LINEAR,
        borderValue=0,
    )
    col_sums = rotated.sum(axis=0, dtype=np.float64)
    row_sums = rotated.sum(axis=1, dtype=np.float64)
    return float(np.sum(col_sums * col_sums) + np.sum(row_sums * row_sums))


def _estimate_angle(core_mask: np.ndarray) -> float:
    """Грубый + точный проход по проекционному профилю. 0.0 — наклон не найден."""
    canvas, center = _build_profile_canvas(core_mask)

    coarse_angles = [float(a) for a in np.arange(-_MAX_ANGLE, _MAX_ANGLE + 0.001, 2.0)]
    if 0.0 not in coarse_angles:
        coarse_angles.append(0.0)

    coarse_scores = {}
    best_angle = 0.0
    best_score = -1.0
    for angle in coarse_angles:
        score = _projection_score(canvas, center, angle)
        coarse_scores[angle] = score
        if score > best_score:
            best_score = score
            best_angle = angle

    zero_score = coarse_scores.get(0.0, _projection_score(canvas, center, 0.0))
    median_score = float(np.median(list(coarse_scores.values())))

    fine_start = max(-_MAX_ANGLE, best_angle - 2.0)
    fine_end = min(_MAX_ANGLE, best_angle + 2.0)
    for angle in np.arange(fine_start, fine_end + 1e-6, 0.5):
        score = _projection_score(canvas, center, float(angle))
        if score > best_score:
            best_score = score
            best_angle = float(angle)

    # Мёртвая зона и порог уверенности пика: прямая манга не должна «дрожать».
    if abs(best_angle) < _DEADZONE_DEG:
        return 0.0
    if zero_score <= 0.0 or best_score < zero_score * _MIN_PEAK_VS_ZERO:
        return 0.0
    if best_score < median_score * _MIN_PEAK_VS_MEDIAN:
        return 0.0

    return float(np.clip(round(best_angle * 2.0) / 2.0, -_MAX_ANGLE, _MAX_ANGLE))


def _rotate_points(
    xs: np.ndarray,
    ys: np.ndarray,
    cx: float,
    cy: float,
    angle_deg: float,
) -> Tuple[np.ndarray, np.ndarray]:
    """Поворот точек вокруг (cx, cy) по матрице `cv2.getRotationMatrix2D`."""
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    dx = xs - cx
    dy = ys - cy
    return (
        cos_a * dx + sin_a * dy + cx,
        -sin_a * dx + cos_a * dy + cy,
    )


def _dense_obb(
    obb_mask: np.ndarray,
    x1: int,
    y1: int,
    roi_w: int,
    roi_h: int,
    rotation: float,
) -> Optional[Tuple[float, float, float, float]]:
    """Плотный повёрнутый прямоугольник вокруг пикселей маски под углом rotation."""
    ys, xs = np.nonzero(obb_mask)
    if xs.size == 0:
        return None

    page_x = xs.astype(np.float64) + x1
    page_y = ys.astype(np.float64) + y1
    center_x = x1 + roi_w / 2.0
    center_y = y1 + roi_h / 2.0

    # Переход в выпрямленную систему координат рамки (u, v): текст, наклонённый
    # по часовой на rotation, разворачиваем против часовой на тот же угол.
    u, v = _rotate_points(page_x, page_y, center_x, center_y, rotation)
    min_u, max_u = float(u.min()), float(u.max())
    min_v, max_v = float(v.min()), float(v.max())

    pad = max(6, int(min(roi_w, roi_h) * 0.06))
    obb_w = (max_u - min_u) + 2 * pad
    obb_h = (max_v - min_v) + 2 * pad
    cu = (min_u + max_u) / 2.0
    cv = (min_v + max_v) / 2.0

    # Центр обратно в координаты страницы.
    cx_arr, cy_arr = _rotate_points(
        np.array([cu]), np.array([cv]), center_x, center_y, -rotation
    )
    cx = float(cx_arr[0])
    cy = float(cy_arr[0])

    if obb_w < 12 or obb_h < 12 or obb_w * obb_h > roi_w * roi_h * 1.35:
        return None
    return cx, cy, obb_w, obb_h


def estimate_text_angle_and_obb(
    image_bgr: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    class_id: int,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Tuple[float, Optional[Tuple[float, float, float, float]]]:
    """
    Возвращает (rotation_deg, obb_px_or_none).
    obb_px = (cx, cy, obb_w, obb_h) в пикселях страницы, если найден значимый наклон;
    иначе (0.0, None).
    """
    img_h, img_w = image_bgr.shape[:2]
    x1 = int(max(0, min(img_w, x1)))
    y1 = int(max(0, min(img_h, y1)))
    x2 = int(max(0, min(img_w, x2)))
    y2 = int(max(0, min(img_h, y2)))
    roi_w, roi_h = x2 - x1, y2 - y1

    # Шаг 2. Предфильтр непригодных рамок.
    if roi_h < 18 or roi_w < 18:
        return 0.0, None

    roi_bgr = image_bgr[y1:y2, x1:x2]
    if roi_bgr.size == 0:
        return 0.0, None
    roi_gray = cv2.cvtColor(roi_bgr, cv2.COLOR_BGR2GRAY)

    # Шаг 1. Маска ядер символов.
    if class_id in (0, 1) and float(np.mean(roi_gray > 195)) >= 0.45:
        core_mask = _bright_bubble_core(roi_gray)
    else:
        core_mask = _stroke_core(image_bgr, x1, y1, x2, y2)

    unet_used = False
    unet_mask = None
    if class_id == 2 and brush_model and brush_model != "opencv":
        unet_mask = predict_text_brush_mask(
            image_bgr,
            x1,
            y1,
            x2,
            y2,
            model_name=brush_model,
            threshold=brush_threshold,
            extra_dilate=0,
            max_side=brush_max_side,
        )
        if unet_mask is not None and np.count_nonzero(unet_mask) > 0:
            filtered = cv2.bitwise_and(core_mask, unet_mask)
            min_keep = max(25, int(roi_h * roi_w * 0.004))
            if np.count_nonzero(filtered) >= min_keep:
                core_mask = filtered
                unet_used = True

    min_pixels = max(25, int(roi_h * roi_w * 0.005))
    if np.count_nonzero(core_mask) < min_pixels:
        return 0.0, None

    components = _significant_components(core_mask, min_area=6)
    if len(components) < 2:
        if len(components) == 0:
            return 0.0, None
        if _single_component_aspect(core_mask) < _MIN_SINGLE_ASPECT:
            return 0.0, None

    # Шаг 3–4. Оценка угла и защита от ложных срабатываний.
    rotation = _estimate_angle(core_mask)
    if abs(rotation) < 0.5:
        return 0.0, None

    # Шаг 5. Плотный повёрнутый прямоугольник.
    obb_mask = core_mask if not unet_used or unet_mask is None else cv2.bitwise_or(unet_mask, core_mask)
    obb = _dense_obb(obb_mask, x1, y1, roi_w, roi_h, rotation)
    if obb is None:
        return 0.0, None

    return rotation, obb


__all__ = ["estimate_text_angle_and_obb"]
