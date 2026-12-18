"""Единый справочник тайтла (термины и персонажи) и общий синопсис.

Основа — таблица ``glossary``: у записи есть ``entry_type`` (``term`` или
``character``) и поля персонажа (``original_name``, ``description``, ``role``).
Старые API глоссария/персонажей остаются совместимыми обёртками.
"""
from __future__ import annotations

from typing import Any

REFERENCE_TYPES = {"term", "character"}


def normalize_reference_payload(data: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    out: dict[str, Any] = {}

    def pick(*keys: str) -> Any:
        for key in keys:
            if key in data and data[key] is not None:
                return data[key]
        return None

    entry_type = pick("entry_type", "type")
    if entry_type is not None:
        entry_type = str(entry_type).strip().lower() or "term"
        if entry_type not in REFERENCE_TYPES:
            raise ValueError("Тип записи справочника должен быть term или character")
        out["entry_type"] = entry_type

    jap = pick("jap_word", "japanese")
    rus = pick("rus_word", "title")
    name = pick("name")
    original = pick("original_name")
    if not partial:
        if rus is None:
            rus = name
        if not str(rus or "").strip():
            raise ValueError("Имя/обозначение записи обязательно")
        entry_type_value = out.get("entry_type") or "term"
        out["entry_type"] = entry_type_value
    if rus is not None:
        out["rus_word"] = str(rus).strip()
    if jap is not None:
        out["jap_word"] = str(jap).strip()
    if name is not None and rus is None:
        out["rus_word"] = str(name).strip()
    if original is not None:
        out["original_name"] = str(original).strip()
        if jap is None:
            out["jap_word"] = str(original).strip()
    if "original_name" in out and jap is not None:
        out["jap_word"] = str(jap).strip()
    context = pick("context")
    description = pick("description")
    role = pick("role")
    if context is not None:
        out["context"] = str(context).strip()
    if description is not None:
        out["description"] = str(description).strip()
    if role is not None:
        out["role"] = str(role).strip()
    # Для персонажа дублируем совместимые поля, не теряя исходные различия.
    if out.get("entry_type") == "character":
        if "original_name" in out and "jap_word" not in out and not partial:
            out["jap_word"] = out["original_name"]
        if "jap_word" in out and "original_name" not in out and not partial:
            out["original_name"] = out["jap_word"]
        if "description" in out and "context" not in out and not partial:
            out["context"] = out["description"] or out.get("role", "")
        if "context" in out and "description" not in out and not partial:
            out["description"] = out["context"]
        if not partial and "role" not in out:
            out["role"] = ""
        if not partial and "description" not in out:
            out["description"] = out.get("context", "")
        if not partial and "original_name" not in out:
            out["original_name"] = out.get("jap_word", "")
    else:
        if not partial:
            out.setdefault("jap_word", "")
            out.setdefault("context", "")
            out.setdefault("original_name", "")
            out.setdefault("description", "")
            out.setdefault("role", "")
    return out


def serialize_reference(row: Any) -> dict[str, Any]:
    if hasattr(row, "keys"):
        get = lambda key, default="": row[key] if key in row.keys() else default  # noqa: E731
    else:
        get = lambda key, default="": getattr(row, key, default)  # noqa: E731
    return {
        "id": int(get("id", 0)),
        "title_id": int(get("title_id", 0)),
        "entry_type": str(get("entry_type", "term") or "term"),
        "jap_word": str(get("jap_word", "") or ""),
        "rus_word": str(get("rus_word", "") or ""),
        "context": str(get("context", "") or ""),
        "original_name": str(get("original_name", "") or ""),
        "description": str(get("description", "") or ""),
        "role": str(get("role", "") or ""),
    }


def serialize_character_from_reference(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": entry["id"],
        "title_id": entry["title_id"],
        "name": entry.get("rus_word") or "",
        "original_name": entry.get("original_name") or entry.get("jap_word") or "",
        "description": entry.get("description") or entry.get("context") or "",
        "role": entry.get("role") or "",
    }


def speakers_from_reference(entries: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for entry in entries:
        value = (entry.get("rus_word") or "").strip()
        if value:
            names.append(value)
    return names


__all__ = [
    "REFERENCE_TYPES",
    "normalize_reference_payload",
    "serialize_character_from_reference",
    "serialize_reference",
    "speakers_from_reference",
]
