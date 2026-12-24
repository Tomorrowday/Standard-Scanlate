# routers/ai_handlers/ocr_endpoint.py
# MangaOCR-распознавание по координатам бабла: кэш изображения страницы,
# поиск текущего блока (block_id / координаты / IoU) и запись результата в БД

import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple
import cv2
import numpy as np
from fastapi import HTTPException
from PIL import Image
from scanlate.translator.database import get_db
from scanlate.translator.schemas import OcrRequest
from scanlate.translator.services.ocr import ocr_image_region
from scanlate.translator.services.original_font_size import estimate_original_text_metrics_base
from scanlate.translator.services.page_service import get_active_global_settings

_ocr_cache_lock = threading.Lock()
_cached_page_image: Tuple[Optional[int], Optional[float], Optional[Image.Image]] = (None, None, None)


def _get_cached_page_image(page_id: int, file_path: str) -> Image.Image:
    """Возвращает PIL.Image из кэша, если страница и mtime файла не изменились."""
    global _cached_page_image
    mtime = os.path.getmtime(file_path)

    with _ocr_cache_lock:
        c_id, c_mtime, c_img = _cached_page_image
        if c_id == page_id and c_mtime == mtime and c_img is not None:
            return c_img

    img = Image.open(file_path).convert("RGB")
    with _ocr_cache_lock:
        _cached_page_image = (page_id, mtime, img)
    return img


def perform_ocr(req: OcrRequest):
    """Распознавание японского текста (MangaOCR) по координатам с учётом угла поворота."""
    try:
        with get_db() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT file_path FROM pages WHERE id = ?", (req.page_id,))
            row = cursor.fetchone()

            if not row or not os.path.exists(row["file_path"]):
                raise HTTPException(status_code=404, detail="Файл страницы не найден")

            # Читаем блоки страницы, чтобы передать OCR соседние рамки (маскирование чужого текста)
            cursor.execute(
                "SELECT id, x, y, width, height, class_id, original_font_size, original_ink_box "
                "FROM text_blocks WHERE page_id = ?",
                (req.page_id,),
            )
            block_rows = cursor.fetchall()

        # Текущий блок ищем сначала по id от клиента, затем по совпадению координат (точность 1e-3)
        blocks: List[Dict[str, Any]] = [
            {
                "id": str(block["id"]),
                "x": float(block["x"]),
                "y": float(block["y"]),
                "width": float(block["width"]),
                "height": float(block["height"]),
                "class_id": int(block["class_id"] or 0),
                "original_font_size": block["original_font_size"],
                "original_ink_box": block["original_ink_box"],
            }
            for block in block_rows
        ]

        def _is_same_block(block: Dict[str, Any]) -> bool:
            return (
                abs(block["x"] - req.x) <= 1e-3
                and abs(block["y"] - req.y) <= 1e-3
                and abs(block["width"] - req.width) <= 1e-3
                and abs(block["height"] - req.height) <= 1e-3
            )

        # 1. Приоритет — точный block_id, присланный клиентом: никакая эвристика не нужна
        current_idx: Optional[int] = None
        if req.block_id:
            current_idx = next(
                (i for i, block in enumerate(blocks) if block["id"] == str(req.block_id)),
                None,
            )

        # 2. Фолбэк — блок ещё не сохранён в БД: ищем по точному совпадению координат
        if current_idx is None:
            current_idx = next(
                (i for i, block in enumerate(blocks) if _is_same_block(block)), None
            )

        # 3. Фолбэк — рамку подвинули вручную без сохранения: узнаём блок по IoU,
        # иначе он попал бы в other_boxes и замаскировал сам себя
        if current_idx is None:
            req_x1, req_y1 = req.x, req.y
            req_x2, req_y2 = req.x + req.width, req.y + req.height
            req_area = max(1e-9, req.width * req.height)
            best_iou = 0.0
            best_idx: Optional[int] = None
            for i, block in enumerate(blocks):
                bx1, by1 = block["x"], block["y"]
                bx2, by2 = bx1 + block["width"], by1 + block["height"]
                ix1, iy1 = max(req_x1, bx1), max(req_y1, by1)
                ix2, iy2 = min(req_x2, bx2), min(req_y2, by2)
                if ix2 <= ix1 or iy2 <= iy1:
                    continue
                inter = (ix2 - ix1) * (iy2 - iy1)
                union = req_area + max(1e-9, block["width"] * block["height"]) - inter
                iou = inter / union
                if iou > best_iou:
                    best_iou = iou
                    best_idx = i
            # Порог 0.45: ручной ресайз рамки перед сохранением даёт IoU ~0.55
            if best_idx is not None and best_iou >= 0.45:
                current_idx = best_idx

        if req.class_id is not None:
            current_class_id = int(req.class_id)
        else:
            current_class_id = blocks[current_idx]["class_id"] if current_idx is not None else 0
        other_boxes: List[Dict[str, Any]] = [
            block for i, block in enumerate(blocks) if i != current_idx
        ]

        image = _get_cached_page_image(req.page_id, str(row["file_path"]))
        cfg = get_active_global_settings()
        ocr_model = cfg.get("ocr_model") or "hayai-ocr-v2.7-supernova"

        # Кегль оригинала: для уже измеренного блока берём из БД, для нового
        # (нарисованного вручную) или ещё не измеренного — считаем по скану.
        existing_orig = (
            blocks[current_idx].get("original_font_size") if current_idx is not None else None
        )
        existing_ink_box = (
            blocks[current_idx].get("original_ink_box") if current_idx is not None else None
        )
        original_font_size: Optional[float] = None
        original_ink_box: Optional[str] = (
            str(existing_ink_box) if existing_ink_box else None
        )
        if existing_orig is not None:
            try:
                parsed_orig = float(existing_orig)
                if parsed_orig > 0:
                    original_font_size = parsed_orig
            except (TypeError, ValueError):
                original_font_size = None
        if original_font_size is None:
            image_bgr = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2BGR)
            metrics = estimate_original_text_metrics_base(
                image_bgr,
                {
                    "x": req.x,
                    "y": req.y,
                    "width": req.width,
                    "height": req.height,
                    "rotation": req.rotation or 0.0,
                },
                class_id=current_class_id,
                brush_model=str(cfg.get("brush_model") or "opencv"),
                brush_threshold=float(cfg.get("brush_threshold") or 0.5),
                brush_max_side=int(cfg.get("brush_max_side") or 512),
            )
            if metrics is not None:
                original_font_size = metrics["font_size"]
                if metrics.get("ink_box"):
                    original_ink_box = json.dumps(metrics["ink_box"])

        text = ocr_image_region(
            image,
            req.x,
            req.y,
            req.width,
            req.height,
            rotation=req.rotation or 0.0,
            class_id=current_class_id,
            other_boxes=other_boxes,
            ocr_model_name=ocr_model,
        )

        # Если блок уже сохранён в БД (например, пользователь переключил страницу во время авто-OCR),
        # записываем распознанный текст напрямую в БД, чтобы он не пропал
        from scanlate.translator.database import db_session

        if req.block_id and text:
            with db_session() as cur:
                cur.execute(
                    """
                    UPDATE text_blocks
                    SET jap_text = ?,
                        status = CASE WHEN status = 'translated' THEN 'translated' ELSE 'ocr-done' END
                    WHERE id = ? AND page_id = ? AND (jap_text IS NULL OR TRIM(jap_text) = '')
                    """,
                    (text, str(req.block_id), req.page_id),
                )
        if req.block_id and original_font_size is not None:
            with db_session() as cur:
                cur.execute(
                    "UPDATE text_blocks "
                    "SET original_font_size = ?, original_ink_box = COALESCE(?, original_ink_box) "
                    "WHERE id = ? AND page_id = ?",
                    (original_font_size, original_ink_box, str(req.block_id), req.page_id),
                )

        return {
            "success": True,
            "text": text,
            "original_font_size": original_font_size,
            "original_ink_box": original_ink_box,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


__all__ = ["perform_ocr", "_get_cached_page_image"]
