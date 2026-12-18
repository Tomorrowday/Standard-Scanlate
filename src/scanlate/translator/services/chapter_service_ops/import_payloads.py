# services/chapter_service_ops/import_payloads.py
# Импорт готового JSON-перевода главы: реплики, спикеры, форма баблов и статусы

import json
import re
from typing import Any, Dict
from scanlate.translator.database import get_db, db_session
from scanlate.translator.logger import logger
from scanlate.translator.services.page_service_ops.free_text_reshape import (
    clamp_free_text_aspect_ratio,
    get_image_size_fast,
    reshape_free_text_box,
)


def import_chapter_dialogue_payload(chapter_id: int, file_bytes: bytes) -> Dict[str, Any]:
    text = file_bytes.decode("utf-8").strip()

    if "```" in text:
        match = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
        if match:
            text = match.group(1).strip()

    data = json.loads(text)

    if isinstance(data, list):
        dialogues = data
    elif isinstance(data, dict):
        dialogues = data.get("dialogues")
        if not dialogues or not isinstance(dialogues, list):
            raise ValueError("В JSON отсутствует список реплик")
    else:
        raise ValueError("Неверный формат JSON файла")

    with get_db() as conn:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT auto_oval_bubble, auto_reshape_free_text, free_text_aspect_ratio
            FROM global_settings WHERE id = 1
            """
        )
        setting_row = cur.fetchone()
        auto_oval_enabled = bool(setting_row["auto_oval_bubble"]) if setting_row else True
        reshape_enabled = bool(setting_row["auto_reshape_free_text"]) if setting_row else False
        reshape_ratio = clamp_free_text_aspect_ratio(
            setting_row["free_text_aspect_ratio"] if setting_row else 1.5
        )

        cur.execute(
            """
            SELECT tb.id, tb.page_id, tb.rus_text, tb.speaker, tb.order_index, tb.class_id,
                   tb.shape, tb.font_size, tb.x, tb.y, tb.width, tb.height,
                   p.page_number, p.file_path, p.clean_path
            FROM text_blocks tb
            JOIN pages p ON p.id = tb.page_id
            WHERE p.chapter_id = ?
            ORDER BY p.page_number ASC, tb.order_index ASC
            """,
            (chapter_id,)
        )
        existing_blocks = [dict(r) for r in cur.fetchall()]

    by_uuid: Dict[str, dict] = {b["id"]: b for b in existing_blocks}
    by_page_order: Dict[str, dict] = {f"{b['page_number']}-{b['order_index']}": b for b in existing_blocks}

    page_blocks_list: Dict[int, list] = {}
    for b in existing_blocks:
        page_blocks_list.setdefault(b["page_number"], []).append(b)

    updated_count = 0
    updated_speakers_count = 0
    updated_page_ids: set[int] = set()

    # Размеры страниц читаются из заголовка файла и кэшируются по page_id:
    # на главе из сотен баблов это не должно превращаться в N+1 открытий.
    page_size_cache: Dict[int, Any] = {}

    def _page_image_size(block: dict):
        page_id = int(block["page_id"])
        if page_id not in page_size_cache:
            file_path = block.get("file_path")
            page_size_cache[page_id] = get_image_size_fast(file_path) if file_path else None
        return page_size_cache[page_id]

    with db_session() as cur_session:
        for item in dialogues:
            if not isinstance(item, dict):
                continue
            # LLM часто возвращает null для пустых/SFX-реплик: .strip() у None падал.
            key_id = str(item.get("id") or "").strip()
            ru_text = str(item.get("ru") or "").strip()
            imported_speaker = str(item.get("speaker") or "").strip()

            if not key_id or (not ru_text and not imported_speaker):
                continue

            target_block = None

            if "-" in key_id and not len(key_id) > 30:
                parts = key_id.split("-")
                if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                    p_num = int(parts[0])
                    b_num = int(parts[1])

                    target_block = by_page_order.get(f"{p_num}-{b_num}")
                    if not target_block and p_num in page_blocks_list:
                        p_list = page_blocks_list[p_num]
                        if 1 <= b_num <= len(p_list):
                            target_block = p_list[b_num - 1]

            if not target_block and key_id in by_uuid:
                target_block = by_uuid[key_id]

            if not target_block:
                continue

            real_block_id = target_block["id"]
            final_ru = ru_text if ru_text else target_block["rus_text"]
            final_spk = target_block["speaker"]

            if imported_speaker and (not target_block["speaker"] or target_block["speaker"] != imported_speaker):
                final_spk = imported_speaker
                updated_speakers_count += 1

            new_status = "translated" if final_ru else "ocr-done"

            new_shape = target_block.get("shape", "rect")
            if int(target_block.get("class_id") or 0) == 0 and auto_oval_enabled:
                new_shape = "ellipse" if final_ru else "rect"

            # Авто-переориентация Free-Text: только переход пустого перевода в
            # непустой и только на уже заклиненной странице (иначе клин обрежет
            # вертикальный японский текст по старым координатам).
            reshaped = None
            had_translation = bool((target_block.get("rus_text") or "").strip())
            if (
                reshape_enabled
                and int(target_block.get("class_id") or 0) == 2
                and not had_translation
                and ru_text
                and target_block.get("clean_path")
            ):
                size = _page_image_size(target_block)
                if size:
                    reshaped = reshape_free_text_box(
                        target_block["x"],
                        target_block["y"],
                        target_block["width"],
                        target_block["height"],
                        size[0],
                        size[1],
                        reshape_ratio,
                    )

            geom_x, geom_y, geom_w, geom_h = (
                reshaped
                if reshaped
                else (
                    target_block["x"],
                    target_block["y"],
                    target_block["width"],
                    target_block["height"],
                )
            )

            cur_session.execute(
                """
                UPDATE text_blocks
                SET rus_text = ?, speaker = ?, shape = ?, status = ?,
                    x = ?, y = ?, width = ?, height = ?
                WHERE id = ?
                """,
                (
                    final_ru,
                    final_spk,
                    new_shape,
                    new_status,
                    geom_x,
                    geom_y,
                    geom_w,
                    geom_h,
                    real_block_id,
                )
            )
            updated_count += 1
            if final_ru:
                updated_page_ids.add(int(target_block["page_id"]))

        # Статус `translated` — только страницам, куда реально записан перевод.
        if updated_page_ids:
            placeholders = ",".join("?" for _ in updated_page_ids)
            cur_session.execute(
                f"""
                UPDATE pages
                SET status = 'translated'
                WHERE id IN ({placeholders}) AND status != 'done'
                """,
                tuple(updated_page_ids)
            )

    logger.info(
        f"Импорт главы {chapter_id}: обновлено реплик: {updated_count}, спикеров: {updated_speakers_count}"
    )

    return {
        "updated_count": updated_count,
        "updated_speakers_count": updated_speakers_count,
        "updated_page_ids": sorted(updated_page_ids),
        "total_records": len(dialogues),
    }
