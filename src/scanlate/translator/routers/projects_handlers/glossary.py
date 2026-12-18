# routers/projects_handlers/glossary.py
# Старый API «Глоссарий»: совместимая обёртка над единым справочником
# (термины = записи glossary с entry_type != 'character').

from fastapi import HTTPException
from scanlate.translator.database import db_session, get_db
from scanlate.translator.schemas import GlossaryItemCreate, GlossaryItemUpdate
from scanlate.translator.services.dictionary import invalidate_glossary_cache
from scanlate.translator.services.reference import serialize_reference


def get_glossary(title_id: int):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM glossary WHERE title_id = ? AND COALESCE(entry_type, 'term') != 'character' ORDER BY id DESC",
            (title_id,),
        )
        items = [serialize_reference(r) for r in cursor.fetchall()]
    return {"success": True, "items": items}


def add_glossary_item(title_id: int, req: GlossaryItemCreate):
    if not req.rus_word.strip():
        raise HTTPException(status_code=400, detail="Русское имя или обозначение персонажа обязательно")

    jap_word_clean = req.jap_word.strip() if req.jap_word else ""
    rus_word_clean = req.rus_word.strip()
    context_clean = req.context.strip() if req.context else ""

    with db_session() as cur:
        cur.execute(
            "INSERT INTO glossary (title_id, jap_word, rus_word, context, entry_type, original_name, description, role) "
            "VALUES (?, ?, ?, ?, 'term', '', '', '')",
            (title_id, jap_word_clean, rus_word_clean, context_clean),
        )
        item_id = cur.lastrowid
        row = cur.execute("SELECT * FROM glossary WHERE id = ?", (item_id,)).fetchone()

    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_reference(row)}


def update_glossary_item(title_id: int, entry_id: int, req: GlossaryItemUpdate):
    """Обновляет японское имя, перевод или описание термина глоссария."""
    updates: dict = {}
    if req.jap_word is not None:
        updates["jap_word"] = req.jap_word.strip()
    if req.rus_word is not None:
        rus_word_clean = req.rus_word.strip()
        if not rus_word_clean:
            raise HTTPException(status_code=400, detail="Русское имя или обозначение персонажа обязательно")
        updates["rus_word"] = rus_word_clean
    if req.context is not None:
        updates["context"] = req.context.strip()

    with db_session() as cur:
        row = cur.execute(
            "SELECT id FROM glossary WHERE id = ? AND title_id = ? AND COALESCE(entry_type, 'term') != 'character'",
            (entry_id, title_id),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Термин глоссария не найден")
        if updates:
            set_clause = ", ".join(f"{column} = ?" for column in updates)
            cur.execute(
                f"UPDATE glossary SET {set_clause} WHERE id = ? AND title_id = ?",
                (*updates.values(), entry_id, title_id),
            )
        row = cur.execute("SELECT * FROM glossary WHERE id = ?", (entry_id,)).fetchone()
    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_reference(row)}


def delete_glossary_item(title_id: int, entry_id: int):
    with db_session() as cur:
        cur.execute(
            "DELETE FROM glossary WHERE id = ? AND title_id = ? AND COALESCE(entry_type, 'term') != 'character'",
            (entry_id, title_id),
        )
    invalidate_glossary_cache(title_id)
    return {"success": True}
