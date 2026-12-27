import os
import time
from fastapi import HTTPException
from scanlate.translator.database import get_db, db_session
from scanlate.translator.schemas import SpotCleanRequest
from scanlate.translator.routers.pages_handlers.common import clear_legacy_clean_backups, page_clean_lock
from scanlate.translator.services.clean_history import (
    capture_clean_baseline,
    record_clean_step,
    resolve_existing_clean_path,
)
from scanlate.translator.services.cleaner import (
    spot_clean_region,
    load_image_cv2_with_layout,
    probe_image_channel_layout,
    save_image_cv2,
    release_vram,
)
from scanlate.translator.services.page_service import get_active_global_settings
from scanlate.translator.services.page_service_ops.active_settings import get_clean_use_lama_by_class
from scanlate.translator.services.page_service_ops.page_status import resolve_clean_status


def spot_clean_page(page_id: int, req: SpotCleanRequest):
    # Сериализуем клин одной страницы (чтение clean/*.png -> инпейнт -> запись).
    with page_clean_lock(page_id):
        return _spot_clean_page_locked(page_id, req)


def _spot_clean_page_locked(page_id: int, req: SpotCleanRequest):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT p.file_path, p.clean_path, p.status
            FROM pages p
            WHERE p.id = ?
            """,
            (page_id,)
        )
        page_row = cursor.fetchone()

    if not page_row:
        raise HTTPException(status_code=404, detail="Страница не найдена")

    orig_path = str(page_row["file_path"])
    existing_clean = resolve_existing_clean_path(orig_path, page_row["clean_path"])
    baseline = capture_clean_baseline(existing_clean)

    source_path = existing_clean if existing_clean else orig_path

    if not os.path.exists(source_path):
        raise HTTPException(status_code=404, detail="Исходный файл страницы не найден")

    try:
        image, channel_layout = load_image_cv2_with_layout(source_path)
        if orig_path != source_path:
            channel_layout.grayscale = probe_image_channel_layout(orig_path).grayscale
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть изображение: {e}")

    box_dict = {
        "x": req.x,
        "y": req.y,
        "width": req.width,
        "height": req.height,
        "rotation": req.rotation or 0.0,
        "shape": req.shape or "rect",
        "class_id": req.class_id if req.class_id is not None else 0,
    }
    cfg = get_active_global_settings()
    clean_model_name = cfg.get("clean_model") or "anime-manga-big-lama.pt"
    downscale = bool(cfg.get("lama_downscale", 0))
    brush_model = str(cfg.get("brush_model") or "opencv")
    brush_threshold = float(cfg.get("brush_threshold") or 0.5)
    brush_extra_dilate = int(cfg.get("brush_extra_dilate") or 0)
    brush_max_side = int(cfg.get("brush_max_side") or 512)
    class_use_lama = get_clean_use_lama_by_class(cfg)

    try:
        used_method = spot_clean_region(
            image, box_dict,
            method=req.method or "auto",
            clean_model_name=clean_model_name,
            brush_model=brush_model,
            brush_threshold=brush_threshold,
            brush_extra_dilate=brush_extra_dilate,
            brush_max_side=brush_max_side,
            downscale=downscale,
            class_use_lama=class_use_lama,
        )
    finally:
        release_vram()

    from scanlate.library.paths import page_clean_path

    final_clean_path = str(page_clean_path(orig_path))
    os.makedirs(os.path.dirname(final_clean_path), exist_ok=True)

    if not save_image_cv2(final_clean_path, image, channel_layout):
        raise HTTPException(status_code=500, detail="Не удалось сохранить заклиненный файл")

    new_status = resolve_clean_status(page_row["status"])

    with db_session() as cur:
        cur.execute("UPDATE pages SET clean_path = ?, status = ? WHERE id = ?", (final_clean_path, new_status, page_id))

    record_clean_step(page_id, orig_path, final_clean_path, baseline)
    clear_legacy_clean_backups(orig_path)

    return {
        "success": True,
        "clean_path": final_clean_path,
        "page_status": new_status,
        "method": used_method,
        "timestamp": int(time.time() * 1000)
    }
