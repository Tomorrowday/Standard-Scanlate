# services/original_font_size.py
# Оценка кегля оригинального текста по маске штрихов на скане.
#
# Используются те же маски, что и в клине/оценке угла:
#   * ядра штрихов обеих полярностей (`stroke_cores`) — для светлых и тёмных
#     баблов, SFX и текста на арте;
#   * U-Net-маска текста (`models/brush`) — только как подсказка «где текст»
#     для Free-Text: пересекаем её с ядрами штрихов, чтобы не измерять арт.
# Обводка/ореол в измерение не входят: работаем с ядрами штрихов, а не с
# выращенной маской обводки или мазком кисти (у U-Net-маски есть запас на клин).
# Результат переводится в em-кегль, нормализованный на высоту страницы 1200px.

import math
from typing import Any, Dict, List, Mapping, Optional, Tuple

import cv2
import numpy as np

from scanlate.translator.services.cleaner_ops.brush_unet_mask import predict_text_brush_mask
from scanlate.translator.services.cleaner_ops.image_io import get_box_geometry
from scanlate.translator.services.cleaner_ops.stroke_cores import (
    extract_polarity_candidates,
    filter_text_components,
)

# Базовая высота страницы, в единицах которой хранится/сравнивается кегль.
BASE_PAGE_HEIGHT = 1200.0
# Видимая высота иероглифа относительно em-кегля шрифта.
CJK_GLYPH_INK_RATIO = 0.88
MIN_BASE_FONT_SIZE = 6.0
MAX_BASE_FONT_SIZE = 160.0
# Технический пояс вокруг рамки (как в angle_estimator/stroke_mask).
_OUTER_PAD = 6


def _weighted_median(values, weights) -> float:
    order = sorted(range(len(values)), key=lambda i: values[i])
    total = float(sum(weights))
    acc = 0.0
    for i in order:
        acc += float(weights[i])
        if acc >= total / 2.0:
            return float(values[i])
    return float(values[order[-1]])


def _upright_affine_points(
    cx: float, cy: float, bw: int, bh: int, rot: float
) -> Tuple[np.ndarray, np.ndarray]:
    """Точки аффинного перевода повёрнутой рамки в выпрямленный патч."""
    rad = math.radians(rot)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    src_pts = np.float32([
        [cx - (bw / 2.0) * cos_a - (-bh / 2.0) * sin_a, cy + (-bw / 2.0) * sin_a + (-bh / 2.0) * cos_a],
        [cx + (bw / 2.0) * cos_a - (-bh / 2.0) * sin_a, cy + (bw / 2.0) * sin_a + (-bh / 2.0) * cos_a],
        [cx - (bw / 2.0) * cos_a - (bh / 2.0) * sin_a, cy + (-bw / 2.0) * sin_a + (bh / 2.0) * cos_a],
    ])
    dst_pts = np.float32([[0, 0], [bw, 0], [0, bh]])
    return src_pts, dst_pts


def _bright_bubble_core(roi_gray: np.ndarray) -> np.ndarray:
    """Тёмные штрихи внутри светлой области (запасной путь для баблов)."""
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
        # Стенка/контур бабла или фон, срезанный краем ROI.
        if touches_edge and (cw > w * 0.45 or ch > h * 0.45):
            continue
        sub = labels[y:y + ch, x:x + cw]
        core[y:y + ch, x:x + cw][sub == lbl] = 255
    return core


def _extract_core_mask(
    image_np: np.ndarray,
    x1: int,
    y1: int,
    x2: int,
    y2: int,
    *,
    class_id: int,
    brush_model: str,
    brush_threshold: float,
    brush_max_side: int,
) -> np.ndarray:
    """Маска ядер штрихов текста в ROI [y1:y2, x1:x2] (без обводки/ореола)."""
    img_h, img_w = image_np.shape[:2]
    x1 = int(max(0, min(img_w, x1)))
    y1 = int(max(0, min(img_h, y1)))
    x2 = int(max(0, min(img_w, x2)))
    y2 = int(max(0, min(img_h, y2)))
    roi_h, roi_w = y2 - y1, x2 - x1
    if roi_h < 6 or roi_w < 6:
        return np.zeros((max(1, roi_h), max(1, roi_w)), dtype=np.uint8)

    ext_x1 = max(0, x1 - _OUTER_PAD)
    ext_y1 = max(0, y1 - _OUTER_PAD)
    ext_x2 = min(img_w, x2 + _OUTER_PAD)
    ext_y2 = min(img_h, y2 + _OUTER_PAD)
    pad_left = x1 - ext_x1
    pad_top = y1 - ext_y1

    ext_gray = cv2.cvtColor(image_np[ext_y1:ext_y2, ext_x1:ext_x2], cv2.COLOR_BGR2GRAY)
    roi_gray = ext_gray[pad_top:pad_top + roi_h, pad_left:pad_left + roi_w]

    min_side = min(roi_h, roi_w)
    bh_k = max(9, min(25, int(min_side * 0.18) | 1))
    kernel_sizes = [bh_k, min(41, bh_k * 2 + 1)]

    dark_cand = extract_polarity_candidates(ext_gray, "dark", kernel_sizes)
    dark_core, dark_score = filter_text_components(dark_cand, pad_top, pad_left, roi_h, roi_w)
    light_cand = extract_polarity_candidates(ext_gray, "light", kernel_sizes)
    light_core, light_score = filter_text_components(light_cand, pad_top, pad_left, roi_h, roi_w)

    min_pixels = max(25, int(roi_h * roi_w * 0.004))

    # Полярность выбираем по фону, а не только по эвристическому score:
    # на светлом фоне буквы тёмные (score светлой маски может быть выше
    # из-за мелких фрагментов фона), на тёмном — светлые. Если предпочтительная
    # маска пустая/слишком бедная, пробуем вторую полярность.
    median_bg = float(np.median(roi_gray))
    if median_bg < 105.0:
        preferred = (light_core, light_score, dark_core, dark_score)
    elif median_bg > 170.0:
        preferred = (dark_core, dark_score, light_core, light_score)
    else:
        if dark_score >= light_score:
            preferred = (dark_core, dark_score, light_core, light_score)
        else:
            preferred = (light_core, light_score, dark_core, dark_score)

    first_core, first_score, second_core, second_score = preferred
    if first_score > 0 and np.count_nonzero(first_core) >= min_pixels:
        primary = first_core
    elif second_score > 0 and np.count_nonzero(second_core) >= min_pixels:
        primary = second_core
    elif first_score > 0:
        primary = first_core
    elif second_score > 0:
        primary = second_core
    else:
        primary = np.zeros((roi_h, roi_w), dtype=np.uint8)

    if np.count_nonzero(primary) < min_pixels:
        # Запасной путь: простые тёмные компоненты на светлом фоне.
        fallback = _bright_bubble_core(roi_gray)
        if np.count_nonzero(fallback) >= min_pixels:
            primary = fallback

    # Free-Text: U-Net-маска (если включена) отсекает арт вокруг текста.
    if class_id == 2 and brush_model and brush_model.casefold() != "opencv":
        unet_mask = predict_text_brush_mask(
            image_np, x1, y1, x2, y2,
            model_name=brush_model,
            threshold=brush_threshold,
            extra_dilate=0,
            max_side=brush_max_side,
        )
        if unet_mask is not None and unet_mask.shape[:2] == (roi_h, roi_w):
            filtered = cv2.bitwise_and(primary, unet_mask)
            if np.count_nonzero(filtered) >= min_pixels:
                primary = filtered

    return primary


def _glyph_ink_px_from_core(core: np.ndarray) -> Optional[float]:
    """
    Устойчивая оценка высоты глифа (px) по маске ядер штрихов.

    Штрихи группируются в глифы лёгкой дилатацией 3x3 (слипшиеся пары
    глифов делятся по вытянутости), мелкий шум/скринтон отбрасывается,
    итог — взвешенная по площади медиана: плотные иероглифы весят больше
    точек пунктуации, а слипшиеся пары не утягивают оценку вверх.
    """
    if core is None or core.size == 0:
        return None
    binary = (core > 0).astype(np.uint8)
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    if num_labels <= 1:
        return None

    areas = sorted(
        (int(stats[lbl, cv2.CC_STAT_AREA]) for lbl in range(1, num_labels)),
        reverse=True,
    )
    max_area = areas[0]
    top_areas = areas[:min(8, len(areas))]
    ref_area = float(np.median(top_areas))
    area_threshold = max(4, int(max(max_area * 0.01, ref_area * 0.05)))

    clean = np.zeros_like(binary)
    kept_any = False
    for lbl in range(1, num_labels):
        if int(stats[lbl, cv2.CC_STAT_AREA]) < area_threshold:
            continue
        x = int(stats[lbl, cv2.CC_STAT_LEFT])
        y = int(stats[lbl, cv2.CC_STAT_TOP])
        w = int(stats[lbl, cv2.CC_STAT_WIDTH])
        h = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        sub = labels[y:y + h, x:x + w] == lbl
        clean[y:y + h, x:x + w][sub] = 255
        kept_any = True
    if not kept_any:
        clean = binary * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    grouped = cv2.dilate(clean, kernel, iterations=1)
    num_groups, labels_g, stats_g, _ = cv2.connectedComponentsWithStats(grouped, connectivity=8)

    sizes = []
    weights = []
    for lbl in range(1, num_groups):
        x = int(stats_g[lbl, cv2.CC_STAT_LEFT])
        y = int(stats_g[lbl, cv2.CC_STAT_TOP])
        w = int(stats_g[lbl, cv2.CC_STAT_WIDTH])
        h = int(stats_g[lbl, cv2.CC_STAT_HEIGHT])
        sub = (clean[y:y + h, x:x + w] > 0) & (labels_g[y:y + h, x:x + w] == lbl)
        if not np.any(sub):
            continue
        ys, xs = np.nonzero(sub)
        bw = float(xs.max() - xs.min() + 1)
        bh = float(ys.max() - ys.min() + 1)
        area = float(sub.sum())
        long_s = max(bw, bh)
        short_s = min(bw, bh)
        # Два и более слипшихся глифа: вытянутый, но не тонкий штрих.
        if short_s > 0 and long_s / short_s >= 1.6 and short_s / long_s >= 0.35:
            parts = max(2, int(round(long_s / short_s)))
            size = long_s / parts
        else:
            size = long_s
        sizes.append(size)
        weights.append(area)

    if not sizes:
        return None
    return _weighted_median(sizes, weights)


def _core_bbox_normalized(core: np.ndarray) -> Optional[List[float]]:
    """Нормированный bbox штрихов текста внутри рамки: [x, y, width, height] в долях 0..1."""
    if core is None or core.size == 0:
        return None
    ys, xs = np.nonzero(core > 0)
    if len(xs) == 0:
        return None
    h, w = core.shape[:2]
    if h <= 0 or w <= 0:
        return None
    x1 = int(xs.min())
    x2 = int(xs.max()) + 1
    y1 = int(ys.min())
    y2 = int(ys.max()) + 1
    return [
        round(x1 / float(w), 4),
        round(y1 / float(h), 4),
        round((x2 - x1) / float(w), 4),
        round((y2 - y1) / float(h), 4),
    ]


def _measure_original_text_px(
    image_bgr: np.ndarray,
    box: Mapping[str, Any],
    *,
    class_id: Optional[int] = None,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Optional[Tuple[float, Optional[List[float]]]]:
    """Видимая высота глифа (px) + нормированный bbox текста внутри рамки."""
    if image_bgr is None or image_bgr.size == 0:
        return None
    if class_id is None:
        class_id = int(box.get("class_id", 0) or 0)

    img_h, img_w = image_bgr.shape[:2]
    cx, cy, bw, bh, rot, _ = get_box_geometry(image_bgr, dict(box))

    if abs(rot) < 0.5:
        x1 = max(0, int(cx - bw / 2.0))
        y1 = max(0, int(cy - bh / 2.0))
        x2 = min(img_w, x1 + bw)
        y2 = min(img_h, y1 + bh)
        if x2 - x1 < 6 or y2 - y1 < 6:
            return None
        work_img = image_bgr
        rx1, ry1, rx2, ry2 = x1, y1, x2, y2
    else:
        src_pts, dst_pts = _upright_affine_points(cx, cy, bw, bh, rot)
        matrix = cv2.getAffineTransform(src_pts, dst_pts)
        work_img = cv2.warpAffine(
            image_bgr, matrix, (bw, bh),
            flags=cv2.INTER_CUBIC, borderMode=cv2.BORDER_REPLICATE,
        )
        rx1, ry1, rx2, ry2 = 0, 0, bw, bh

    core = _extract_core_mask(
        work_img, rx1, ry1, rx2, ry2,
        class_id=int(class_id),
        brush_model=brush_model,
        brush_threshold=brush_threshold,
        brush_max_side=brush_max_side,
    )
    glyph_px = _glyph_ink_px_from_core(core)
    if glyph_px is None or not math.isfinite(glyph_px) or glyph_px < 2.0:
        return None
    return float(glyph_px), _core_bbox_normalized(core)


def estimate_original_text_metrics_px(
    image_bgr: np.ndarray,
    box: Mapping[str, Any],
    *,
    class_id: Optional[int] = None,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Optional[Dict[str, Any]]:
    """Метрики оригинала в px: высота глифа и bbox текста внутри рамки."""
    measured = _measure_original_text_px(
        image_bgr,
        box,
        class_id=class_id,
        brush_model=brush_model,
        brush_threshold=brush_threshold,
        brush_max_side=brush_max_side,
    )
    if measured is None:
        return None
    glyph_px, ink_box = measured
    return {"glyph_px": glyph_px, "ink_box": ink_box}


def estimate_original_font_size_px(
    image_bgr: np.ndarray,
    box: Mapping[str, Any],
    *,
    class_id: Optional[int] = None,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Optional[float]:
    """
    Оценивает видимую высоту глифа оригинала (px скана) внутри рамки box.
    Для повёрнутых блоков рамка предварительно выпрямляется. None — если
    текстовые штрихи выделить не удалось.
    """
    measured = _measure_original_text_px(
        image_bgr,
        box,
        class_id=class_id,
        brush_model=brush_model,
        brush_threshold=brush_threshold,
        brush_max_side=brush_max_side,
    )
    return measured[0] if measured is not None else None


def estimate_original_text_metrics_base(
    image_bgr: np.ndarray,
    box: Mapping[str, Any],
    *,
    class_id: Optional[int] = None,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Optional[Dict[str, Any]]:
    """
    Метрики оригинала в единицах базовой страницы 1200px:
    `font_size` (em-кегль) и `ink_box` ([x, y, width, height] в долях рамки).
    """
    measured = estimate_original_text_metrics_px(
        image_bgr,
        box,
        class_id=class_id,
        brush_model=brush_model,
        brush_threshold=brush_threshold,
        brush_max_side=brush_max_side,
    )
    if measured is None:
        return None
    page_h = max(1, int(image_bgr.shape[0]))
    glyph_px = float(measured["glyph_px"])
    em_px = glyph_px / CJK_GLYPH_INK_RATIO
    base = em_px * BASE_PAGE_HEIGHT / float(page_h)
    base = float(np.clip(base, MIN_BASE_FONT_SIZE, MAX_BASE_FONT_SIZE))
    return {
        "font_size": round(base, 2),
        "ink_box": measured.get("ink_box"),
    }


def estimate_original_font_size_base(
    image_bgr: np.ndarray,
    box: Mapping[str, Any],
    *,
    class_id: Optional[int] = None,
    brush_model: str = "opencv",
    brush_threshold: float = 0.5,
    brush_max_side: int = 512,
) -> Optional[float]:
    """
    Возвращает оценку em-кегля оригинала в единицах базовой страницы 1200px
    (в тех же единицах хранится ручной `font_size` блока).
    """
    metrics = estimate_original_text_metrics_base(
        image_bgr,
        box,
        class_id=class_id,
        brush_model=brush_model,
        brush_threshold=brush_threshold,
        brush_max_side=brush_max_side,
    )
    return metrics["font_size"] if metrics is not None else None


__all__ = [
    "BASE_PAGE_HEIGHT",
    "CJK_GLYPH_INK_RATIO",
    "MIN_BASE_FONT_SIZE",
    "MAX_BASE_FONT_SIZE",
    "estimate_original_text_metrics_px",
    "estimate_original_font_size_px",
    "estimate_original_text_metrics_base",
    "estimate_original_font_size_base",
]
