# services/page_service_ops/detect_page.py
# Автодетект баблов на странице через YOLO + OCR японского текста

import json
import os
import time
import uuid
from typing import List, Dict, Any, Tuple, Optional

from PIL import Image
import cv2
import numpy as np
from scanlate.translator.database import get_db, db_session
from scanlate.translator.services.cleaner import release_vram
from scanlate.translator.services.detector import detect_and_filter_bubbles
from scanlate.translator.services.detector_ops import estimate_text_angle_and_obb
from scanlate.translator.services.ocr import ocr_image_region
from scanlate.translator.services.original_font_size import estimate_original_text_metrics_base
from scanlate.translator.services.page_service_ops.active_settings import get_active_global_settings


def detect_page_bubbles_service(
    page_id: int,
    conf_override: Optional[float] = None,
    auto_oval_override: Optional[bool] = None
) -> Tuple[List[Dict[str, Any]], str, float]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT file_path, status FROM pages WHERE id = ?", (page_id,))
        row = cursor.fetchone()

    if not row or not os.path.exists(str(row["file_path"])):
        raise ValueError("Файл не найден на диске")

    file_path = str(row["file_path"])

    cfg = get_active_global_settings()
    detector_model = cfg.get("detector_model") or "v3.3.pt"
    ocr_model = cfg.get("ocr_model") or "hayai-ocr-v2.7-supernova"
    detect_conf = conf_override if conf_override is not None else float(cfg.get("detect_conf", 0.25))
    detect_sfx = bool(cfg.get("show_sfx", 0))

    # Авто-определение угла наклона текста: отдельный флаг на каждый класс.
    angle_flags = {
        0: bool(cfg.get("auto_angle_bubble", 0)),
        1: bool(cfg.get("auto_angle_thought", 0)),
        2: bool(cfg.get("auto_angle_free_text", 0)),
        3: bool(cfg.get("auto_angle_sfx", 0)),
    }
    brush_model = cfg.get("brush_model") or "opencv"
    brush_threshold = float(cfg.get("brush_threshold", 0.5) or 0.5)
    brush_max_side = int(cfg.get("brush_max_side", 512) or 512)

    default_pad = {
        "tight": "tight",
        "fit": "tight",
        "loose": "loose",
        "auto": "auto",
        "safe": "auto",
    }.get(str(cfg.get("default_padding") or "auto"), "auto")
    # Инверсия полярности: default_hyphenation=true означает «с переносами»,
    # а min_hyphens=1 (true) в блоке — наоборот, режим No-Hyph (без переносов).
    min_hyphens = not bool(cfg.get("default_hyphenation", 1))
    default_stroke = bool(cfg.get("default_stroke", 0))
    default_text_align = (
        cfg.get("default_text_align")
        if cfg.get("default_text_align") in ("left", "center", "right")
        else "center"
    )
    auto_font_size = bool(cfg.get("auto_font_size", 1))
    try:
        fixed_font_size = max(8, min(60, int(cfg.get("fixed_font_size", 14) or 14)))
    except (TypeError, ValueError):
        fixed_font_size = 14

    font_bubble = cfg.get("font_bubble") or "v_CCFaceFront"
    font_thought = cfg.get("font_thought") or "v_CCFaceFront"
    font_free_text = cfg.get("font_free_text") or "v_CCFaceFront"
    font_sfx = cfg.get("font_sfx") or "v_Mighty Zeo 2.0"

    start_time = time.time()
    try:
        image = Image.open(file_path).convert("RGB")

        raw_boxes = detect_and_filter_bubbles(
            image,
            model_name=detector_model,
            conf_threshold=float(detect_conf),
            detect_sfx=detect_sfx
        )
        boxes: List[Dict[str, Any]] = [dict(b) for b in raw_boxes]

        # BGR-копия страницы нужна для авто-угла и замера кегля оригинала
        # (один раз на страницу).
        angle_enabled = any(angle_flags.values())
        image_bgr = cv2.cvtColor(np.array(image), cv2.COLOR_RGB2BGR)
        img_h, img_w = image_bgr.shape[:2]

        # Сначала собираем все метаданные и выполняем OCR ВНЕ транзакции:
        # OCR страницы занимает 5–30 секунд, и открытый write-lock SQLite на это
        # время блокирует heartbeat таймера, сохранение других страниц и глоссарий.
        rows_to_insert: List[Tuple[Any, ...]] = []
        for idx, b in enumerate(boxes):
            block_id = str(uuid.uuid4())
            cls_id = int(b.get("class_id", 0))
            block_shape = "rect"

            if cls_id == 0:
                block_font = font_bubble
            elif cls_id == 1:
                block_font = font_thought
            elif cls_id == 2:
                block_font = font_free_text
            else:
                block_font = font_sfx

            b["id"] = block_id
            b["class_id"] = cls_id
            b["shape"] = block_shape
            b["font_family"] = block_font
            b["font_size"] = None if auto_font_size else fixed_font_size
            b["padding_mode"] = default_pad
            b["min_hyphens"] = min_hyphens
            b["hanging_punctuation"] = True
            b["text_align"] = default_text_align
            b["has_stroke"] = default_stroke
            b["text_color"] = "black"

            rot = 0.0
            if angle_enabled and angle_flags.get(cls_id, False):
                x1 = int(max(0, round(float(b["x"]) * img_w)))
                y1 = int(max(0, round(float(b["y"]) * img_h)))
                x2 = int(min(img_w, round((float(b["x"]) + float(b["width"])) * img_w)))
                y2 = int(min(img_h, round((float(b["y"]) + float(b["height"])) * img_h)))
                rot, obb = estimate_text_angle_and_obb(
                    image_bgr,
                    x1,
                    y1,
                    x2,
                    y2,
                    cls_id,
                    brush_model=brush_model,
                    brush_threshold=brush_threshold,
                    brush_max_side=brush_max_side,
                )
                if abs(rot) >= 0.5 and obb is not None:
                    cx, cy, obb_w, obb_h = obb
                    new_w = max(0.005, min(1.0, obb_w / float(img_w)))
                    new_h = max(0.005, min(1.0, obb_h / float(img_h)))
                    b["width"] = new_w
                    b["height"] = new_h
                    b["x"] = max(0.0, min(1.0 - new_w, cx / float(img_w) - new_w / 2.0))
                    b["y"] = max(0.0, min(1.0 - new_h, cy / float(img_h) - new_h / 2.0))
                else:
                    rot = 0.0
            b["rotation"] = rot

            # Размер и отпечаток оригинала по реальным штрихам текста (для Auto-кегля).
            orig_metrics = estimate_original_text_metrics_base(
                image_bgr,
                b,
                class_id=cls_id,
                brush_model=brush_model,
                brush_threshold=brush_threshold,
                brush_max_side=brush_max_side,
            )
            b["original_font_size"] = orig_metrics["font_size"] if orig_metrics else None
            b["original_ink_box"] = (
                json.dumps(orig_metrics["ink_box"])
                if orig_metrics and orig_metrics.get("ink_box")
                else None
            )

            other_boxes = [boxes[j] for j in range(len(boxes)) if j != idx]
            jap_text = ocr_image_region(
                image,
                float(b["x"]),
                float(b["y"]),
                float(b["width"]),
                float(b["height"]),
                rotation=rot,
                class_id=cls_id,
                other_boxes=other_boxes,
                ocr_model_name=ocr_model,
            )
            b["jap_text"] = jap_text
            b["status"] = "ocr-done" if jap_text else "new"

            rows_to_insert.append((
                block_id, page_id, cls_id, b["x"], b["y"], b["width"], b["height"], rot, jap_text, b["order_index"],
                b["font_size"], block_font, block_shape, default_pad, int(min_hyphens), int(default_stroke), b["status"],
                b["original_font_size"], b["original_ink_box"], int(b["hanging_punctuation"]), b["text_align"],
            ))

        # Быстрая запись (< 2 мс): удаление старых блоков и вставка новых.
        with db_session() as cur:
            cur.execute("DELETE FROM text_blocks WHERE page_id = ?", (page_id,))
            if rows_to_insert:
                cur.executemany(
                    """
                    INSERT OR REPLACE INTO text_blocks (
                        id, page_id, class_id, x, y, width, height, rotation, jap_text, order_index, 
                        font_size, font_family, text_color, shape, padding_mode, min_hyphens, has_stroke, status,
                        original_font_size, original_ink_box, hanging_punctuation, text_align
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'black', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows_to_insert,
                )

            # Повторный детект удалил блоки вместе с переводом, поэтому статус
            # всегда актуализируем (в т.ч. для cleaned/translated/done).
            # После успешного сканирования страница всегда считается проверенной —
            # даже если блоков не найдено. Иначе пустая страница остаётся raw и
            # автоматически пересканируется при каждом открытии.
            new_status = "detected"
            cur.execute("UPDATE pages SET status = ? WHERE id = ?", (new_status, page_id))

        elapsed = round(time.time() - start_time, 4)
        return boxes, new_status, elapsed
    finally:
        release_vram()
