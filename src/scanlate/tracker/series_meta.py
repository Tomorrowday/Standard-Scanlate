"""Единый справочник и синопсис тайтла через карточку серии трекера.

Записи живут в ``glossary`` (entry_type=term|character) и привязаны к
``translator_titles.id``. Старые разделы /glossary и /characters оставлены
совместимыми обёртками; основной новый API — /reference.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from scanlate.library import ensure_translator_title_orm, resolve_library_root
from scanlate.tracker.errors import AppError, NotFoundError
from scanlate.tracker.models import Series
from scanlate.translator.models import GlossaryEntry
from scanlate.translator.services.reference import (
    normalize_reference_payload,
    serialize_character_from_reference,
    serialize_reference,
)

router = APIRouter(prefix="/api/series", tags=["series-meta"])


class GlossaryPayload(BaseModel):
    jap_word: str = ""
    rus_word: str
    context: str = ""


class GlossaryPatch(BaseModel):
    jap_word: str | None = None
    rus_word: str | None = None
    context: str | None = None


class CharacterPayload(BaseModel):
    name: str
    original_name: str = ""
    description: str = ""
    role: str = ""


class CharacterPatch(BaseModel):
    name: str | None = None
    original_name: str | None = None
    description: str | None = None
    role: str | None = None


def _root(request: Request):
    with request.app.state.db.session() as session:
        return resolve_library_root(session, request.app.state.config)


def _title_for_series(request: Request, series_id: int):
    root = _root(request)
    with request.app.state.db.session() as session:
        series = session.get(Series, series_id)
        if series is None:
            raise NotFoundError("Тайтл не найден")
        title = ensure_translator_title_orm(session, root, series)
        session.flush()
        return int(title.id), int(series.id)


def _serialize_glossary(row: GlossaryEntry) -> dict[str, Any]:
    return serialize_reference(row)


def _serialize_character(row: GlossaryEntry) -> dict[str, Any]:
    return serialize_character_from_reference(serialize_reference(row))


def _is_character(row: GlossaryEntry) -> bool:
    return str(getattr(row, "entry_type", "term") or "term") == "character"


@router.get("/{series_id}/meta")
def get_series_meta(series_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        series = session.get(Series, series_id)
        if series is None:
            raise NotFoundError("Тайтл не найден")
        title = ensure_translator_title_orm(session, root, series)
        session.flush()
        entries = list(
            session.scalars(
                select(GlossaryEntry)
                .where(GlossaryEntry.title_id == title.id)
                .order_by(GlossaryEntry.id.desc())
            ).all()
        )
        terms = [r for r in entries if not _is_character(r)]
        characters = [r for r in entries if _is_character(r)]
        return {
            "series_id": series.id,
            "translator_title_id": int(title.id),
            "description": series.description or "",
            "reference": [_serialize_glossary(r) for r in entries],
            "glossary": [_serialize_glossary(r) for r in terms],
            "characters": [_serialize_character(r) for r in characters],
        }


@router.get("/{series_id}/reference")
def list_series_reference(series_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        rows = list(
            session.scalars(
                select(GlossaryEntry)
                .where(GlossaryEntry.title_id == title_id)
                .order_by(GlossaryEntry.id.desc())
            ).all()
        )
        return {"success": True, "items": [_serialize_glossary(r) for r in rows]}


@router.post("/{series_id}/reference")
def add_series_reference(series_id: int, payload: dict, request: Request) -> dict[str, Any]:
    try:
        data = normalize_reference_payload(payload)
    except ValueError as exc:
        raise AppError(str(exc)) from exc
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = GlossaryEntry(title_id=title_id, **data)
        session.add(row)
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_glossary(row)}


@router.put("/{series_id}/reference/{entry_id}")
def update_series_reference(
    series_id: int, entry_id: int, payload: dict, request: Request
) -> dict[str, Any]:
    try:
        data = normalize_reference_payload(payload, partial=True)
    except ValueError as exc:
        raise AppError(str(exc)) from exc
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, entry_id)
        if row is None or int(row.title_id) != title_id:
            raise NotFoundError("Запись справочника не найдена")
        for key, value in data.items():
            if hasattr(row, key):
                setattr(row, key, value)
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_glossary(row)}


@router.delete("/{series_id}/reference/{entry_id}")
def delete_series_reference(series_id: int, entry_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, entry_id)
        if row is not None and int(row.title_id) == title_id:
            session.delete(row)
            session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True}


@router.get("/{series_id}/glossary")
def list_series_glossary(series_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        rows = list(
            session.scalars(
                select(GlossaryEntry)
                .where(GlossaryEntry.title_id == title_id)
                .order_by(GlossaryEntry.id.desc())
            ).all()
        )
        terms = [r for r in rows if not _is_character(r)]
        return {"success": True, "items": [_serialize_glossary(r) for r in terms]}


@router.post("/{series_id}/glossary")
def add_series_glossary(series_id: int, payload: GlossaryPayload, request: Request) -> dict[str, Any]:
    if not payload.rus_word.strip():
        raise AppError("Русское имя или обозначение персонажа обязательно")
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = GlossaryEntry(
            title_id=title_id,
            jap_word=payload.jap_word.strip(),
            rus_word=payload.rus_word.strip(),
            context=payload.context.strip(),
            entry_type="term",
            original_name="",
            description="",
            role="",
        )
        session.add(row)
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_glossary(row)}


@router.put("/{series_id}/glossary/{entry_id}")
def update_series_glossary(
    series_id: int, entry_id: int, payload: GlossaryPatch, request: Request
) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, entry_id)
        if row is None or int(row.title_id) != title_id or _is_character(row):
            raise NotFoundError("Термин глоссария не найден")
        if payload.jap_word is not None:
            row.jap_word = payload.jap_word.strip()
        if payload.rus_word is not None:
            if not payload.rus_word.strip():
                raise AppError("Русское имя или обозначение персонажа обязательно")
            row.rus_word = payload.rus_word.strip()
        if payload.context is not None:
            row.context = payload.context.strip()
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_glossary(row)}


@router.delete("/{series_id}/glossary/{entry_id}")
def delete_series_glossary(series_id: int, entry_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, entry_id)
        if row is not None and int(row.title_id) == title_id and not _is_character(row):
            session.delete(row)
            session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True}


@router.get("/{series_id}/characters")
def list_series_characters(series_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        rows = list(
            session.scalars(
                select(GlossaryEntry)
                .where(GlossaryEntry.title_id == title_id)
                .order_by(GlossaryEntry.id.desc())
            ).all()
        )
        characters = [r for r in rows if _is_character(r)]
        return {"success": True, "items": [_serialize_character(r) for r in characters]}


@router.post("/{series_id}/characters")
def add_series_character(series_id: int, payload: CharacterPayload, request: Request) -> dict[str, Any]:
    if not payload.name.strip():
        raise AppError("Имя персонажа обязательно")
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        original = payload.original_name.strip()
        description = payload.description.strip()
        row = GlossaryEntry(
            title_id=title_id,
            jap_word=original,
            rus_word=payload.name.strip(),
            context=description or payload.role.strip(),
            entry_type="character",
            original_name=original,
            description=description,
            role=payload.role.strip(),
        )
        session.add(row)
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_character(row)}


@router.put("/{series_id}/characters/{character_id}")
def update_series_character(
    series_id: int, character_id: int, payload: CharacterPatch, request: Request
) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, character_id)
        if row is None or int(row.title_id) != title_id or not _is_character(row):
            raise NotFoundError("Персонаж не найден")
        if payload.name is not None:
            if not payload.name.strip():
                raise AppError("Имя персонажа обязательно")
            row.rus_word = payload.name.strip()
        if payload.original_name is not None:
            row.original_name = payload.original_name.strip()
            row.jap_word = payload.original_name.strip()
        if payload.description is not None:
            row.description = payload.description.strip()
            row.context = payload.description.strip()
        if payload.role is not None:
            row.role = payload.role.strip()
        session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True, "item": _serialize_character(row)}


@router.delete("/{series_id}/characters/{character_id}")
def delete_series_character(series_id: int, character_id: int, request: Request) -> dict[str, Any]:
    title_id, _ = _title_for_series(request, series_id)
    with request.app.state.db.session() as session:
        row = session.get(GlossaryEntry, character_id)
        if row is not None and int(row.title_id) == title_id and _is_character(row):
            session.delete(row)
            session.flush()
        from scanlate.translator.services.dictionary import invalidate_glossary_cache

        invalidate_glossary_cache(title_id)
        return {"success": True}


__all__ = ["router"]
