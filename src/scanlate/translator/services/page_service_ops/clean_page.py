# services/page_service_ops/clean_page.py
# Пакетный клин баблов страницы (Auto / White / LaMa) и откат клина

import os
from typing import Dict, Optional, Tuple
from scanlate.translator.database import get_db, db_session
from scanlate.translator.services.cleaner import (
    clean_speech_bubble,
    load_image_cv2_with_layout,
    probe_image_channel_layout,
    save_image_cv2,
    release_vram,
)
from scanlate.translator.services.page_service_ops.active_settings import (
    get_active_global_settings,
    get_clean_use_lama_by_class,
)
from scanlate.translator.services.page_service_ops.free_text_reshape import (
    clamp_free_text_aspect_ratio,
    reshape_free_text_box,
)
from scanlate.translator.services.page_service_ops.page_status import resolve_clean_status
from scanlate.translator.logger import logger


def clean_page_bubbles_service(
    page_id: int, clean_mode: str = "auto"
) -> Tuple[Optional[str], str, Dict[str, int], list]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, clean_path, status FROM pages WHERE id = ?", (page_id,))
        page_row = cursor.fetchone()

        if not page_row or not os.path.exists(str(page_row["file_path"])):
            raise ValueError("Файл страницы не найден")

        cursor.execute(
            "SELECT id, x, y, width, height, shape, rotation, rus_text, class_id "
            "FROM text_blocks WHERE page_id = ?",
            (page_id,)
        )
        blocks = [dict(r) for r in cursor.fetchall()]

    cfg = get_active_global_settings()
    clean_model_name = cfg.get("clean_model") or "anime-manga-big-lama.pt"
    # Режим качества LaMa передаём аргументом, без глобального mutable-состояния.
    downscale = bool(cfg.get("lama_downscale", 0))
    brush_model = str(cfg.get("brush_model") or "opencv")
    brush_threshold = float(cfg.get("brush_threshold") or 0.5)
    brush_extra_dilate = int(cfg.get("brush_extra_dilate") or 0)
    brush_max_side = int(cfg.get("brush_max_side") or 512)
    reshape_enabled = bool(cfg.get("auto_reshape_free_text", 0))
    reshape_ratio = clamp_free_text_aspect_ratio(cfg.get("free_text_aspect_ratio", 1.5))
    class_use_lama = get_clean_use_lama_by_class(cfg)

    if not blocks:
        # Пустая страница — не ошибка: в пакетном клине главы её нужно просто
        # пропустить, сохранив уже существующий clean_path (например, ручной клин кистью).
        existing_clean = str(page_row["clean_path"]) if page_row["clean_path"] else None
        return existing_clean, str(page_row["status"]), {"white": 0, "inpaint": 0, "skipped": 1}, []

    from scanlate.library.paths import clean_path_matches_source

    orig_path = str(page_row["file_path"])
    clean_path_raw = str(page_row["clean_path"]) if page_row["clean_path"] else ""
    if clean_path_raw and (
        not os.path.exists(clean_path_raw) or not clean_path_matches_source(clean_path_raw, orig_path)
    ):
        # Клин от низкого скана не используем как основу для апскейленного.
        clean_path_raw = ""

    source_path = clean_path_raw if clean_path_raw else orig_path

    try:
        image, channel_layout = load_image_cv2_with_layout(source_path)
        # Ориентируемся на исходный скан: если он градация серого, clean-файл
        # тоже должен остаться одноканальным даже при повторном клине.
        if orig_path != source_path:
            channel_layout.grayscale = probe_image_channel_layout(orig_path).grayscale
    except Exception as e:
        raise RuntimeError(f"Не удалось открыть изображение: {e}")

    stats = {"white": 0, "inpaint": 0}
    try:
        for box in blocks:
            method = clean_speech_bubble(
                image, box,
                force_mode=clean_mode,
                clean_model_name=clean_model_name,
                brush_model=brush_model,
                brush_threshold=brush_threshold,
                brush_extra_dilate=brush_extra_dilate,
                brush_max_side=brush_max_side,
                downscale=downscale,
                class_use_lama=class_use_lama,
            )
            if method in stats:
                stats[method] += 1
    finally:
        release_vram()

    from scanlate.library.paths import page_clean_path

    clean_path = str(page_clean_path(orig_path))
    os.makedirs(os.path.dirname(clean_path), exist_ok=True)

    save_ok = save_image_cv2(clean_path, image, channel_layout)
    if not save_ok:
        raise RuntimeError(f"Не удалось сохранить заклиненный файл по пути: {clean_path}")

    page_status_str = str(page_row["status"])
    has_rus = any(bool(b.get("rus_text") and b["rus_text"].strip()) for b in blocks)

    new_status = resolve_clean_status(page_status_str, has_rus=has_rus)

    # Клин уже завершён по старым вертикальным координатам — теперь Free-Text
    # можно безопасно переориентировать в горизонталь.
    reshaped_boxes: list = []
    if reshape_enabled:
        img_h, img_w = image.shape[:2]
        for box in blocks:
            if int(box.get("class_id") or 0) != 2:
                continue
            if not (box.get("rus_text") or "").strip():
                continue
            reshaped = reshape_free_text_box(
                box["x"], box["y"], box["width"], box["height"],
                img_w, img_h, reshape_ratio,
            )
            if not reshaped:
                continue
            reshaped_boxes.append({
                "id": box["id"],
                "x": reshaped[0],
                "y": reshaped[1],
                "width": reshaped[2],
                "height": reshaped[3],
            })

    with db_session() as cur:
        cur.execute("UPDATE pages SET clean_path = ?, status = ? WHERE id = ?", (clean_path, new_status, page_id))
        for item in reshaped_boxes:
            cur.execute(
                "UPDATE text_blocks SET x = ?, y = ?, width = ?, height = ? WHERE id = ?",
                (item["x"], item["y"], item["width"], item["height"], item["id"]),
            )

    return clean_path, new_status, stats, reshaped_boxes


def revert_page_clean_service(page_id: int) -> str:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, clean_path, status FROM pages WHERE id = ?", (page_id,))
        page_row = cursor.fetchone()

        if not page_row:
            raise ValueError("Страница не найдена")

        clean_path_raw = page_row["clean_path"]
        if clean_path_raw:
            clean_path = str(clean_path_raw)
            if os.path.exists(clean_path):
                try:
                    os.remove(clean_path)
                    logger.info(f"Файл клина удален: {clean_path}")
                except Exception as e:
                    logger.warning(f"Не удалось удалить файл {clean_path}: {e}")

        cursor.execute("SELECT jap_text, rus_text FROM text_blocks WHERE page_id = ?", (page_id,))
        blocks = cursor.fetchall()

        has_rus = any(bool(b["rus_text"] and b["rus_text"].strip()) for b in blocks)

    new_status = "translated" if has_rus else "detected" if blocks else "raw"

    with db_session() as cur:
        cur.execute("UPDATE pages SET clean_path = NULL, status = ? WHERE id = ?", (new_status, page_id))

    return new_status
