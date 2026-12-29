# services/page_service_ops/save_blocks.py
# Сохранение баблов страницы с валидацией координат и пересчётом статуса страницы

import os
import re
from typing import List
from scanlate.translator.database import db_session
from scanlate.translator.schemas import TextBlockItem


def normalize_text_color(value) -> str:
    """Нормализует цвет текста: black/white или #rrggbb; невалидное -> black."""
    return _normalize_color_or_none(value) or "black"


def _normalize_color_or_none(value) -> str | None:
    raw = str(value or "").strip().lower()
    if not raw:
        return None
    if raw == "black":
        return "black"
    if raw == "white":
        return "white"
    if not raw.startswith("#"):
        raw = "#" + raw
    if re.fullmatch(r"#[0-9a-f]{3}", raw):
        raw = "#" + "".join(ch * 2 for ch in raw[1:])
    if not re.fullmatch(r"#[0-9a-f]{6}", raw):
        return None
    if raw == "#000000":
        return "black"
    if raw == "#ffffff":
        return "white"
    return raw


def save_page_blocks_service(page_id: int, blocks: List[TextBlockItem]) -> str:
    with db_session() as cursor:
        cursor.execute("SELECT status, clean_path FROM pages WHERE id = ?", (page_id,))
        page_row = cursor.fetchone()
        if not page_row:
            raise ValueError("Страница не найдена")

        current_status = str(page_row["status"])
        # Если старый клиент/фронт не прислал original_font_size, не теряем
        # уже измеренное значение при перезаписи блоков страницы.
        cursor.execute(
            "SELECT id, original_font_size, original_ink_box, stroke_color FROM text_blocks WHERE page_id = ?",
            (page_id,),
        )
        existing_orig = {
            str(row["id"]): (
                row["original_font_size"],
                row["original_ink_box"],
                row["stroke_color"],
            )
            for row in cursor.fetchall()
        }
        cursor.execute("DELETE FROM text_blocks WHERE page_id = ?", (page_id,))

        for idx, b in enumerate(blocks):
            current_order = b.order_index if b.order_index else (idx + 1)
            shape_val = b.shape if b.shape in ["rect", "ellipse"] else "rect"
            pad_mode = {
                "tight": "tight",
                "fit": "tight",
                "loose": "loose",
                "auto": "auto",
                "safe": "auto",
            }.get(str(b.padding_mode or ""), "auto")
            min_hyphens_val = 1 if b.min_hyphens is None or b.min_hyphens else 0
            hanging_punctuation_val = (
                1 if b.hanging_punctuation is None or b.hanging_punctuation else 0
            )
            text_align_val = b.text_align if b.text_align in ("left", "center", "right") else "center"
            text_color_val = normalize_text_color(b.text_color)
            class_id_val = int(b.class_id or 0)

            # Баблы можно выносить за пределы страницы: координаты не ограничиваем
            # страницей, оставляем только разумный защитный диапазон и минимальный размер.
            clamped_x = max(-2.0, min(3.0, float(b.x)))
            clamped_y = max(-2.0, min(3.0, float(b.y)))
            clamped_w = max(0.005, min(4.0, float(b.width)))
            clamped_h = max(0.005, min(4.0, float(b.height)))

            raw_rot = float(b.rotation or 0.0)
            normalized_rot = ((raw_rot + 180.0) % 360.0) - 180.0
            existing_orig_size, existing_ink_box, existing_stroke_color = existing_orig.get(
                str(b.id), (None, None, None)
            )
            orig_font_size = (
                b.original_font_size
                if b.original_font_size is not None
                else existing_orig_size
            )
            orig_ink_box = (
                b.original_ink_box
                if b.original_ink_box is not None
                else existing_ink_box
            )
            if b.stroke_color is None:
                # Старый клиент не прислал поле — сохраняем уже выбранный цвет.
                stroke_color_val = existing_stroke_color
            else:
                # Пустая строка — явный сброс на авто-контраст.
                stroke_color_val = _normalize_color_or_none(b.stroke_color)

            cursor.execute(
                """
                INSERT OR REPLACE INTO text_blocks (
                    id, page_id, class_id, x, y, width, height, rotation, jap_text, rus_text, speaker, order_index,
                    font_size, original_font_size, original_ink_box, font_family, is_bold, is_italic, is_uppercase, has_stroke,
                    text_color, stroke_color, shape, padding_mode, padding_x, padding_y, min_hyphens, hanging_punctuation, text_align, status
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    b.id, page_id, class_id_val, clamped_x, clamped_y, clamped_w, clamped_h, round(normalized_rot, 2),
                    b.jap_text, b.rus_text, b.speaker,
                    current_order, b.font_size, orig_font_size, orig_ink_box, b.font_family, int(b.is_bold or False),
                    int(b.is_italic or False), int(b.is_uppercase or False),
                    int(b.has_stroke or False), text_color_val, stroke_color_val, shape_val, pad_mode,
                    b.padding_x, b.padding_y, min_hyphens_val, hanging_punctuation_val, text_align_val, b.status
                )
            )

        has_rus = any(bool(b.rus_text and b.rus_text.strip()) for b in blocks)
        clean_path_val = str(page_row["clean_path"]) if page_row["clean_path"] else ""
        has_clean = bool(clean_path_val and os.path.exists(clean_path_val))

        if current_status == "done":
            page_status = "done"
        elif has_rus:
            page_status = "translated"
        elif has_clean:
            page_status = "cleaned"
        elif blocks:
            page_status = "detected"
        elif current_status in ["detected", "cleaned", "translated"]:
            page_status = "detected"
        else:
            page_status = "raw"

        cursor.execute("UPDATE pages SET status = ? WHERE id = ?", (page_status, page_id))
        cursor.execute("SELECT chapter_id FROM pages WHERE id = ?", (page_id,))
        chapter_row = cursor.fetchone()
        translator_chapter_id = chapter_row["chapter_id"] if chapter_row else None

    if translator_chapter_id is not None:
        try:
            from scanlate.library.links import sync_canonical_chapter_status_sql

            with db_session() as sync_cur:
                sync_canonical_chapter_status_sql(sync_cur, int(translator_chapter_id))
        except Exception:
            pass

    return page_status
