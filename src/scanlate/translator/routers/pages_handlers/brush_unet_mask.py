import base64
import os

import cv2
import numpy as np
from fastapi import HTTPException

from scanlate.translator.database import get_db
from scanlate.translator.ml.models import ml
from scanlate.translator.routers.pages_handlers.common import page_clean_lock
from scanlate.translator.schemas.blocks import BrushUnetMaskRequest
from scanlate.translator.services.clean_history import resolve_existing_clean_path
from scanlate.translator.services.cleaner import load_image_cv2_with_layout
from scanlate.translator.services.cleaner_ops.brush_unet_mask import predict_blocks_text_mask
from scanlate.translator.services.page_service import get_active_global_settings


def brush_unet_mask_page(page_id: int, req: BrushUnetMaskRequest):
    """Строит U-Net-маску по переданным блокам, не изменяя страницу."""
    with page_clean_lock(page_id):
        return _brush_unet_mask_page_locked(page_id, req)


def _brush_unet_mask_page_locked(page_id: int, req: BrushUnetMaskRequest):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT p.file_path, p.clean_path
            FROM pages p
            WHERE p.id = ?
            """,
            (page_id,),
        )
        page_row = cursor.fetchone()

    if not page_row:
        raise HTTPException(status_code=404, detail="Страница не найдена")

    orig_path = str(page_row["file_path"])
    existing_clean = resolve_existing_clean_path(orig_path, page_row["clean_path"])
    source_path = existing_clean if existing_clean else orig_path
    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Исходный файл страницы не найден")

    try:
        image, _layout = load_image_cv2_with_layout(source_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть изображение: {e}")

    cfg = get_active_global_settings()
    brush_model = str(cfg.get("brush_model") or "opencv").strip()
    if not brush_model or brush_model.casefold() == "opencv":
        raise HTTPException(
            status_code=400,
            detail="U-Net-модель маски текста не выбрана в настройках (brush_model = opencv)",
        )

    try:
        # Явная загрузка, чтобы ошибка отсутствующей/битой модели не превратилась
        # внутри predict_text_brush_mask в пустую маску.
        ml.load_brush(brush_model)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось загрузить U-Net-модель: {e}")

    blocks = [block.model_dump() for block in req.blocks]
    if not blocks:
        raise HTTPException(status_code=400, detail="Нет блоков для построения маски")

    try:
        mask = predict_blocks_text_mask(
            image,
            blocks,
            model_name=brush_model,
            threshold=float(cfg.get("brush_threshold") or 0.5),
            extra_dilate=int(cfg.get("brush_extra_dilate") or 0),
            max_side=int(cfg.get("brush_max_side") or 512),
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Ошибка U-Net-маски: {e}")

    nonzero = cv2.findNonZero(mask)
    if nonzero is None:
        return {
            "success": True,
            "empty": True,
            "blocks_total": len(blocks),
            "mask_base64": None,
            "mask_rect": None,
        }

    x, y, w, h = cv2.boundingRect(nonzero)
    crop = np.ascontiguousarray(mask[y:y + h, x:x + w])
    ok, buf = cv2.imencode(".png", crop)
    if not ok:
        raise HTTPException(status_code=500, detail="Не удалось закодировать маску")

    b64 = base64.b64encode(buf.tobytes()).decode("ascii")
    return {
        "success": True,
        "empty": False,
        "blocks_total": len(blocks),
        "mask_base64": f"data:image/png;base64,{b64}",
        "mask_rect": {"x": int(x), "y": int(y), "width": int(w), "height": int(h)},
    }
