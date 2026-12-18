"""Совместимость: библиотечный слой перенесён в ``scanlate.library``.

Оставьте этот модуль тонкой обёрткой, чтобы старые импорты
``scanlate.tracker.library`` продолжали работать. Новая реализация и все
изменения — только в ``src/scanlate/library``.
"""
from __future__ import annotations

from scanlate.library import *  # noqa: F401,F403
from scanlate.library.core import (  # noqa: F401
    _apply_effective_stage_status,
    _chapter_info,
    _chapter_sidecar_payload,
    _clear_directory,
    _delete_path,
    _file_fingerprint,
    _fs,
    _long_path_needed,
    _mark_downstream_stale,
    _norm_key,
    _owner_sets,
    _rebase_path,
    _resolve_chapter_dir,
    _resolve_series_dir,
    _root_from_value,
    _serialize_stage_state,
    _series_sidecar_payload,
    _stage_delete_warnings,
    _translator_chapter_links,
    _unique_dir_name,
)
