# services/page_service_ops/font_size_measure.py
# Ленивый дозамер кегля оригинала для старых/ручных блоков страницы.

import json
import os

from scanlate.translator.database import db_session, get_db
from scanlate.translator.logger import logger
from scanlate.translator.services.cleaner_ops.image_io import load_image_cv2
from scanlate.translator.services.original_font_size import estimate_original_text_metrics_base
from scanlate.translator.services.page_service_ops.active_settings import get_active_global_settings


def backfill_page_original_font_sizes(page_id: int) -> int:
    """
    Считает `original_font_size` и bbox исходного текста (`original_ink_box`)
    для блоков страницы, у которых замер ещё NULL, по оригинальному скану.
    Возвращает число обновлённых. Страницы без пропусков обрабатываются без
    загрузки изображения.
    """
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path FROM pages WHERE id = ?", (page_id,))
        page_row = cursor.fetchone()
        if not page_row:
            return 0
        file_path = str(page_row["file_path"] or "")
        cursor.execute(
            """
            SELECT id, class_id, x, y, width, height, rotation
            FROM text_blocks
            WHERE page_id = ? AND original_font_size IS NULL
            """,
            (page_id,),
        )
        blocks = [dict(r) for r in cursor.fetchall()]

    if not blocks or not file_path or not os.path.exists(file_path):
        return 0

    try:
        image_bgr = load_image_cv2(file_path)
    except Exception as exc:
        logger.warning(f"Дозамер кегля: не удалось открыть страницу {page_id}: {exc}")
        return 0

    cfg = get_active_global_settings()
    brush_model = str(cfg.get("brush_model") or "opencv")
    brush_threshold = float(cfg.get("brush_threshold") or 0.5)
    brush_max_side = int(cfg.get("brush_max_side") or 512)

    updates = []
    for block in blocks:
        metrics = estimate_original_text_metrics_base(
            image_bgr,
            block,
            class_id=int(block.get("class_id") or 0),
            brush_model=brush_model,
            brush_threshold=brush_threshold,
            brush_max_side=brush_max_side,
        )
        # 0 — «попытка замера была, штрихи не найдены»: не повторяем замер
        # на каждой загрузке страницы (NULL оставлен только для новых строк).
        value = float(metrics["font_size"]) if metrics is not None else 0.0
        ink_box_json = (
            json.dumps(metrics["ink_box"])
            if metrics is not None and metrics.get("ink_box")
            else None
        )
        updates.append((value, ink_box_json, str(block["id"])))

    if updates:
        with db_session() as cur:
            for value, ink_box_json, block_id in updates:
                cur.execute(
                    "UPDATE text_blocks SET original_font_size = ?, original_ink_box = ? "
                    "WHERE id = ? AND page_id = ?",
                    (value, ink_box_json, block_id, page_id),
                )
        logger.debug(f"Дозамер кегля оригинала: страница {page_id}, обновлено блоков {len(updates)}")

    return len(updates)


__all__ = ["backfill_page_original_font_sizes"]
