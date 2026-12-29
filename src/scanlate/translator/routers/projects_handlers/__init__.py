"""Ленивые обработчики проектов/настроек: тяжёлые импорты только при вызове."""
from __future__ import annotations

import importlib
from typing import Any

_MAP = {
    "get_global_settings_endpoint": "global_settings",
    "update_global_settings_endpoint": "global_settings",
    "get_available_detectors_endpoint": "global_settings",
    "get_available_cleaners_endpoint": "global_settings",
    "get_available_ocr_models_endpoint": "global_settings",
    "get_available_brush_models_endpoint": "global_settings",
    "VALID_IMAGE_EXTENSIONS": "scanner",
    "EXCLUDED_DIR_NAMES": "scanner",
    "_scan_and_insert_chapters": "scanner",
    "scan_project": "scanner",
    "rescan_project": "scanner",
    "add_chapters_to_title": "scanner",
    "get_projects": "project_crud",
    "get_project_tree": "project_crud",
    "delete_project": "project_crud",
    "update_title_settings": "title_settings",
    "get_title_speakers": "title_settings",
    "get_glossary": "glossary",
    "add_glossary_item": "glossary",
    "update_glossary_item": "glossary",
    "delete_glossary_item": "glossary",
    "get_characters": "characters",
    "add_character": "characters",
    "update_character": "characters",
    "delete_character": "characters",
    "get_reference": "reference",
    "add_reference_entry": "reference",
    "update_reference_entry": "reference",
    "delete_reference_entry": "reference",
    "get_all_detailed_stats": "detailed_stats",
    "recalculate_title_stats": "detailed_stats",
}


def __getattr__(name: str) -> Any:
    module_name = _MAP.get(name)
    if module_name is None:
        raise AttributeError(name)
    module = importlib.import_module(f"{__name__}.{module_name}")
    value = getattr(module, name)
    globals()[name] = value
    return value


__all__ = list(_MAP)
