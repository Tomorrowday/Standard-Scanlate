"""Совместимость: помощники библиотечного режима переводчика.

Реализация перенесена в ``scanlate.library`` (единый библиотечный слой).
Здесь остались только тонкие обёртки, подставляющие актуальный корень
библиотеки из настроек/env/единой БД переводчика.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Optional

from scanlate.library import (  # noqa: F401
    FORBIDDEN_CHARS,
    IMAGE_EXTENSIONS,
    RESERVED_WINDOWS,
    LibraryError,
    build_chapter_sidecar,
    chapter_stage_presence,
    ensure_within_root,
    is_within,
    new_uid,
    number_meta,
    parse_chapter_number,
    read_json,
    readable_chapter_name,
    refresh_chapter_sidecar_file as _refresh_chapter_sidecar_file,
    resolve_library_root_from_db,
    sanitize_name,
    translator_path_violations,
    tree_stats,
    write_json_atomic as _write_json_atomic,
    write_series_sidecar as _write_series_sidecar,
)
from scanlate.library.core import _norm_key  # noqa: F401


def library_root() -> Path:
    """Актуальный корень библиотеки (env > settings в единой БД > конфиг)."""
    from scanlate.translator import config

    return resolve_library_root_from_db(
        config.DB_PATH, config.get_library_root(), base_dir=config.PROJECT_ROOT
    )


def ensure_in_library(path: str | Path, root: str | Path | None = None) -> Path:
    return ensure_within_root(path, root if root is not None else library_root())


def translation_summary(translation_dir: str | Path) -> Dict[str, Any]:
    """Сводка clean/translated главы (принимает папку главы или legacy translation)."""
    from scanlate.library import translation_summary as _summary

    target = Path(translation_dir)
    chapter_dir = target.parent if target.name.lower() == "translation" else target
    return _summary(chapter_dir)


def write_json_atomic(path: str | Path, data: Any, root: str | Path | None = None) -> None:
    target_root = Path(root) if root is not None else library_root()
    _write_json_atomic(path, data, tmp_dir=target_root / ".tmp")


def unique_dir_name(parent: Path, proposed: str, used: Optional[set[str]] = None) -> str:
    from scanlate.library.core import _unique_dir_name

    return _unique_dir_name(parent, proposed, used)


def write_series_sidecar(
    series_dir: Path,
    uid: str,
    name: str,
    translator_title_id: Optional[int],
    root: Optional[str | Path] = None,
    existing: Optional[Dict[str, Any]] = None,
    tracker_series_id: Optional[int] = None,
) -> Dict[str, Any]:
    return _write_series_sidecar(
        series_dir,
        uid,
        name,
        translator_title_id=translator_title_id,
        root=root if root is not None else library_root(),
        existing=existing,
        tracker_series_id=tracker_series_id,
    )


def chapter_stages_summary(chapter_dir: Path) -> Dict[str, bool]:
    return chapter_stage_presence(chapter_dir)


def refresh_chapter_sidecar_file(chapter_dir: str | Path) -> Optional[Dict[str, Any]]:
    return _refresh_chapter_sidecar_file(chapter_dir, library_root())


def validate_library_paths() -> list[Dict[str, Any]]:
    """Список путей в БД переводчика, которые выходят за пределы корня библиотеки."""
    from scanlate.translator.database import get_db

    root = library_root()
    with get_db() as conn:
        return translator_path_violations(conn, root)


def validate_paths_on_startup() -> list[Dict[str, Any]]:
    from scanlate.translator.logger import logger

    violations = validate_library_paths()
    root = library_root()
    if violations:
        first = violations[0]
        logger.error(
            "Найдено путей вне библиотеки %s: %s (например, %s #%s: %s)",
            root,
            len(violations),
            first["table"],
            first["id"],
            first["path"],
        )
    else:
        logger.info("Библиотека переводчика: %s (пути БД внутри корня)", root)
    return violations
