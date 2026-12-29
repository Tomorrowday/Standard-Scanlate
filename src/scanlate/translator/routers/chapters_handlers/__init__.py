"""Ленивые обработчики глав: тяжёлые сервисы импортируются при первом вызове."""
from __future__ import annotations

import importlib
from typing import Any

_MAP = {
    "delete_chapter": "delete_chapter",
    "delete_chapter_library_stage": "delete_chapter",
    "reset_chapter_fonts": "chapter_fonts",
    "apply_chapter_font_size": "chapter_fonts",
    "apply_chapter_hyphenation": "chapter_hyphenation",
    "export_chapter_dialogue": "dialogue_scripts",
    "export_chapter_dialogue_to_folder_endpoint": "dialogue_scripts",
    "import_chapter_dialogue": "dialogue_scripts",
    "pick_and_import_dialogue_endpoint": "dialogue_scripts",
    "import_dialogue_from_folder_endpoint": "dialogue_scripts",
    "open_chapter_raw_folder": "open_folder",
    "get_chapter_timer_status": "chapter_timer",
    "start_chapter_timer": "chapter_timer",
    "stop_chapter_timer": "chapter_timer",
    "WORD_REGEX": "chapter_stats",
    "count_words_in_text": "chapter_stats",
    "recalculate_chapter_stats": "chapter_stats",
    "sync_chapter_files": "sync_files",
}


def __getattr__(name: str) -> Any:
    module_name = _MAP.get(name)
    if module_name is None:
        raise AttributeError(name)
    module = importlib.import_module(f"{__name__}.{module_name}")
    value = getattr(module, name)
    # Подмодуль мог занять имя пакета (delete_chapter и т.п.) — возвращаем функцию.
    globals()[name] = value
    return value


__all__ = list(_MAP)
