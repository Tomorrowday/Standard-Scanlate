from typing import Optional
from scanlate.translator.database import db_session, get_db
from scanlate.translator.schemas import UpdateTitleSettingsRequest


def update_title_settings(title_id: int, req: UpdateTitleSettingsRequest):
    """Обновить синопсис (общее поле тайтла) и базовый размер шрифта."""
    with db_session() as cur:
        if req.description is not None:
            value = req.description.strip()
            cur.execute("UPDATE translator_titles SET description = ? WHERE id = ?", (value, title_id))
            # Общий синопсис: обновляем и каноническую серию трекера.
            cur.execute(
                "UPDATE series SET description = ?, updated_at = CURRENT_TIMESTAMP "
                "WHERE id = (SELECT canonical_series_id FROM translator_titles WHERE id = ?)",
                (value, title_id),
            )
        if req.default_font_size is not None and 8 <= req.default_font_size <= 60:
            cur.execute("UPDATE translator_titles SET default_font_size = ? WHERE id = ?", (int(req.default_font_size), title_id))
        if req.auto_font_scale_with_base is not None:
            cur.execute(
                "UPDATE translator_titles SET auto_font_scale_with_base = ? WHERE id = ?",
                (1 if req.auto_font_scale_with_base else 0, title_id),
            )

    return {
        "success": True,
        "description": req.description,
        "default_font_size": req.default_font_size,
        "auto_font_scale_with_base": req.auto_font_scale_with_base,
    }


def get_title_speakers(title_id: int, chapter_id: Optional[int] = None):
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute("SELECT rus_word FROM glossary WHERE title_id = ?", (title_id,))
        glossary_speakers = [r["rus_word"].strip() for r in cursor.fetchall() if r["rus_word"] and r["rus_word"].strip()]

        if chapter_id:
            cursor.execute(
                """
                SELECT DISTINCT tb.speaker 
                FROM text_blocks tb
                JOIN pages p ON p.id = tb.page_id
                WHERE p.chapter_id = ? AND tb.speaker != ''
                """,
                (chapter_id,)
            )
        else:
            cursor.execute(
                """
                SELECT DISTINCT tb.speaker 
                FROM text_blocks tb
                JOIN pages p ON p.id = tb.page_id
                JOIN translator_chapters c ON c.id = p.chapter_id
                WHERE c.title_id = ? AND tb.speaker != ''
                """,
                (title_id,)
            )
        used_speakers = [r["speaker"].strip() for r in cursor.fetchall() if r["speaker"] and r["speaker"].strip()]

    combined = []
    seen = set()
    for name in glossary_speakers + used_speakers:
        if name and name.lower() not in seen:
            seen.add(name.lower())
            combined.append(name)

    return {"success": True, "speakers": sorted(combined)}
