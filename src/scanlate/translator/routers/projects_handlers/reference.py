"""Единый справочник тайтла (термины и персонажи) — новый API.

Эндпоинты используют таблицу ``glossary`` с полями entry_type/original_name/
description/role. Старые /glossary и /characters остаются совместимыми.
"""
from __future__ import annotations

from fastapi import HTTPException

from scanlate.translator.database import db_session, get_db
from scanlate.translator.services.dictionary import invalidate_glossary_cache
from scanlate.translator.services.reference import (
    normalize_reference_payload,
    serialize_reference,
)


def get_reference(title_id: int, entry_type: str | None = None):
    with get_db() as conn:
        if entry_type:
            rows = conn.execute(
                "SELECT * FROM glossary WHERE title_id = ? AND COALESCE(entry_type, 'term') = ? ORDER BY id DESC",
                (title_id, entry_type),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM glossary WHERE title_id = ? ORDER BY id DESC",
                (title_id,),
            ).fetchall()
    return {"success": True, "items": [serialize_reference(r) for r in rows]}


def add_reference_entry(title_id: int, data: dict):
    try:
        payload = normalize_reference_payload(data, partial=False)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    columns = ["title_id", "jap_word", "rus_word", "context", "entry_type", "original_name", "description", "role"]
    values = [
        title_id,
        payload.get("jap_word", ""),
        payload.get("rus_word", ""),
        payload.get("context", ""),
        payload.get("entry_type", "term"),
        payload.get("original_name", ""),
        payload.get("description", ""),
        payload.get("role", ""),
    ]
    with db_session() as cur:
        cur.execute(
            f"INSERT INTO glossary ({', '.join(columns)}) VALUES ({', '.join('?' for _ in columns)})",
            values,
        )
        item_id = cur.lastrowid
        row = cur.execute("SELECT * FROM glossary WHERE id = ?", (item_id,)).fetchone()
    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_reference(row)}


def update_reference_entry(title_id: int, entry_id: int, data: dict):
    try:
        payload = normalize_reference_payload(data, partial=True)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    allowed = {"entry_type", "jap_word", "rus_word", "context", "original_name", "description", "role"}
    updates = {k: v for k, v in payload.items() if k in allowed}
    with db_session() as cur:
        row = cur.execute(
            "SELECT id FROM glossary WHERE id = ? AND title_id = ?", (entry_id, title_id)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Запись справочника не найдена")
        if updates:
            clause = ", ".join(f"{column} = ?" for column in updates)
            cur.execute(
                f"UPDATE glossary SET {clause} WHERE id = ? AND title_id = ?",
                (*updates.values(), entry_id, title_id),
            )
        row = cur.execute("SELECT * FROM glossary WHERE id = ?", (entry_id,)).fetchone()
    invalidate_glossary_cache(title_id)
    return {"success": True, "item": serialize_reference(row)}


def delete_reference_entry(title_id: int, entry_id: int):
    with db_session() as cur:
        cur.execute(
            "DELETE FROM glossary WHERE id = ? AND title_id = ?", (entry_id, title_id)
        )
    invalidate_glossary_cache(title_id)
    return {"success": True}
