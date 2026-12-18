"""Старый API «Персонажи»: совместимая обёртка над единым справочником.

Персонажи хранятся в ``glossary`` с ``entry_type='character'``; старые поля
name/original_name/description/role отображаются на rus_word/jap_word/
description/role. Таблица ``characters`` остаётся только для отката.
"""
from __future__ import annotations

from fastapi import HTTPException

from scanlate.translator.database import db_session, get_db
from scanlate.translator.schemas import CharacterCreate, CharacterUpdate
from scanlate.translator.services.dictionary import invalidate_glossary_cache
from scanlate.translator.services.reference import (
    serialize_character_from_reference,
    serialize_reference,
)


def _character_by_id(cur, title_id: int, character_id: int):
    return cur.execute(
        "SELECT * FROM glossary WHERE id = ? AND title_id = ? AND COALESCE(entry_type, 'term') = 'character'",
        (character_id, title_id),
    ).fetchone()


def get_characters(title_id: int):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT * FROM glossary WHERE title_id = ? AND COALESCE(entry_type, 'term') = 'character' ORDER BY id DESC",
            (title_id,),
        ).fetchall()
    return {
        "success": True,
        "items": [serialize_character_from_reference(serialize_reference(r)) for r in rows],
    }


def add_character(title_id: int, req: CharacterCreate):
    name = (req.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="Имя персонажа обязательно")
    original = (req.original_name or "").strip()
    description = (req.description or "").strip()
    role = (req.role or "").strip()
    with db_session() as cur:
        cur.execute(
            "INSERT INTO glossary (title_id, jap_word, rus_word, context, entry_type, original_name, description, role) "
            "VALUES (?, ?, ?, ?, 'character', ?, ?, ?)",
            (title_id, original, name, description or role, original, description, role),
        )
        item_id = cur.lastrowid
        row = _character_by_id(cur, title_id, int(item_id))
    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_character_from_reference(serialize_reference(row))}


def update_character(title_id: int, character_id: int, req: CharacterUpdate):
    updates: dict = {}
    if req.name is not None:
        name = req.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="Имя персонажа обязательно")
        updates["rus_word"] = name
    if req.original_name is not None:
        original = req.original_name.strip()
        updates["original_name"] = original
        updates["jap_word"] = original
    if req.description is not None:
        updates["description"] = req.description.strip()
        updates["context"] = req.description.strip()
    if req.role is not None:
        updates["role"] = req.role.strip()
    with db_session() as cur:
        row = _character_by_id(cur, title_id, character_id)
        if not row:
            raise HTTPException(status_code=404, detail="Персонаж не найден")
        if updates:
            clause = ", ".join(f"{column} = ?" for column in updates)
            cur.execute(
                f"UPDATE glossary SET {clause} WHERE id = ? AND title_id = ?",
                (*updates.values(), character_id, title_id),
            )
        row = _character_by_id(cur, title_id, character_id)
    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_character_from_reference(serialize_reference(row))}


def delete_character(title_id: int, character_id: int):
    with db_session() as cur:
        cur.execute(
            "DELETE FROM glossary WHERE id = ? AND title_id = ? AND COALESCE(entry_type, 'term') = 'character'",
            (character_id, title_id),
        )
    invalidate_glossary_cache(title_id)
    return {"success": True}
