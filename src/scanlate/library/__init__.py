"""Единый библиотечный слой Standard Scanlate.

Публичный API пакета: пути и проверки внутри корня, sidecar-файлы, индексация
серий/глав, учёт размеров, удаление этапов (включая подэтапы переводчика),
корзина `.trash`, `.tmp`, кэш миниатюр, поиск/очистка мусора, проверка путей
и перепривязка корня. Трекер и переводчик используют только этот пакет;
старые пути импорта (`scanlate.tracker.library`,
`scanlate.translator.services.library_*`) оставлены тонкими обёртками.
"""
from __future__ import annotations

from .core import *  # noqa: F401,F403
from . import paths as structure  # noqa: F401
from .paths import (  # noqa: F401
    chapter_clean_dir,
    chapter_layout,
    chapter_source_pages,
    chapter_statuses,
    chapter_translated_dir,
    chapter_translation_dir,
    find_chapter_root,
    is_legacy_layout,
    page_clean_dir,
    page_clean_path,
    page_translated_dir,
    page_translated_path,
    page_translation_dir,
    resolve_translation_subdir,
)
from .trash import (  # noqa: F401
    TRASH_DIR_NAME,
    empty_trash,
    ensure_trash_dir,
    list_trash,
    move_to_trash,
    trash_overview,
    trash_root,
)
from .translation import (  # noqa: F401
    STAGE_ALIASES,
    delete_chapter_stage,
    translator_path_violations,
)
from .links import (  # noqa: F401
    ensure_translation_for_chapter,
    ensure_translator_title_orm,
    sync_canonical_chapter_status_sql,
)
from .volumes import (  # noqa: F401
    VOLUME_STAGES,
    delete_volume,
    delete_volume_stage,
    ensure_volume_dir,
    import_volume,
    list_volumes,
    refresh_volume_sidecar,
    refresh_volume_sidecar_file,
    save_volume_markers,
    split_volume,
    volume_info,
    volume_pages,
)
from .integrity import check_integrity  # noqa: F401
from .lifecycle import (  # noqa: F401
    connect_chapter_to_translation,
    consolidate_all_source_dirs,
    mark_chapter_downloaded,
    reconcile_chapter_statuses,
    sync_chapter_folders_and_labels,
    sync_series_chapter_sources,
    validate_image_files,
)
from .migration import migrate_structure  # noqa: F401
from .rename import rename_series_folder  # noqa: F401
from .core import relocate_library_root  # noqa: F401
