"""Удаление и проверка библиотечных подэтапов переводчика (единая реализация).

Здесь нет дублирования путей/учёта размеров: используются помощники из
``scanlate.library.core``. Модуль работает с таблицами переводчика в единой
БД ``data/scanlate.db`` через его sqlite-сессию (ленивый импорт, чтобы
библиотечный пакет не тянул ML/конфиг переводчика при импорте).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

STAGE_ALIASES = {
    "clean": "clean",
    "translation_clean": "clean",
    "translated": "translated",
    "translation_translated": "translated",
    "translation": "translation",
}


def _chapter_row(chapter_id: int):
    from scanlate.translator.database import get_db

    with get_db() as conn:
        return conn.execute(
            """
            SELECT c.id, c.title_id, c.chapter_number, c.folder_path, ch.uid AS uid,
                   t.folder_path AS title_folder
            FROM translator_chapters c
            JOIN translator_titles t ON t.id = c.title_id
            LEFT JOIN chapters ch ON ch.id = c.canonical_chapter_id
            WHERE c.id = ?
            """,
            (chapter_id,),
        ).fetchone()


def _page_has_rus(cur, page_id: int) -> tuple[bool, bool]:
    blocks = cur.execute(
        "SELECT jap_text, rus_text FROM text_blocks WHERE page_id = ?", (page_id,)
    ).fetchall()
    has_rus = any(bool(block["rus_text"] and str(block["rus_text"]).strip()) for block in blocks)
    return bool(blocks), has_rus


def _recalc_after_clean_removed(cur, chapter_id: int) -> None:
    pages = cur.execute(
        "SELECT id, status FROM pages WHERE chapter_id = ?", (chapter_id,)
    ).fetchall()
    for page in pages:
        old_status = str(page["status"] or "")
        if old_status == "done":
            new_status = "done"
        else:
            has_blocks, has_rus = _page_has_rus(cur, int(page["id"]))
            if has_rus:
                new_status = "translated"
            elif has_blocks:
                new_status = "detected"
            else:
                new_status = "raw"
        cur.execute(
            "UPDATE pages SET clean_path = NULL, status = ? WHERE id = ?",
            (new_status, page["id"]),
        )


def _recalc_after_translated_removed(cur, chapter_id: int) -> None:
    pages = cur.execute(
        "SELECT id, status FROM pages WHERE chapter_id = ?", (chapter_id,)
    ).fetchall()
    for page in pages:
        if str(page["status"] or "") != "done":
            continue
        has_blocks, has_rus = _page_has_rus(cur, int(page["id"]))
        if has_rus:
            new_status = "translated"
        elif has_blocks:
            new_status = "detected"
        else:
            new_status = "raw"
        cur.execute("UPDATE pages SET status = ? WHERE id = ?", (new_status, page["id"]))


def _delete_to_trash_setting() -> bool:
    from scanlate.translator.database import get_db

    try:
        with get_db() as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'delete_to_trash'").fetchone()
        if row is None:
            return False
        return str(row[0]).strip().lower() in ("1", "true", "yes", "on")
    except Exception:  # noqa: BLE001 - таблицы settings может не быть в урезанной БД
        return False


def delete_chapter_stage(
    chapter_id: int,
    stage: str,
    confirm: bool = False,
    *,
    root: str | Path | None = None,
    to_trash: bool | None = None,
    allow_legacy: bool = False,
) -> Dict[str, Any]:
    """Удаляет clean/translated или legacy-папку translation. Без confirm — предпросмотр.

    clean и translated живут на одном уровне с raw в папке главы. Для legacy-глав
    (в translation лежат исходные страницы, а raw/retouch/upscale отсутствуют)
    удаление legacy translation дополнительно защищено: confirm=True без
    allow_legacy=True возвращает ошибку LibraryError.
    """
    from scanlate.library.core import (
        LibraryError,
        STAGE_LABELS,
        _delete_path,
        _stage_delete_warnings,
        ensure_within_root,
        refresh_chapter_sidecar_file,
        resolve_library_root_from_db,
        translation_legacy_protection,
        tree_stats,
    )

    key = STAGE_ALIASES.get(str(stage or "").strip().lower())
    if key is None:
        raise LibraryError(f"Неизвестный этап перевода: {stage}")

    row = _chapter_row(chapter_id)
    if not row:
        raise LookupError("Глава не найдена")

    if root is None:
        from scanlate.translator import config as translator_config

        root = resolve_library_root_from_db(
            translator_config.DB_PATH,
            translator_config.get_library_root(),
            base_dir=translator_config.PROJECT_ROOT,
        )
    root_path = Path(root).expanduser().resolve(strict=False)
    if not row["folder_path"]:
        raise LibraryError("У главы не задана папка главы")
    from scanlate.library.paths import (
        chapter_clean_dir,
        chapter_translated_dir,
        find_chapter_root,
    )

    folder = ensure_within_root(row["folder_path"], root_path)
    if folder.name.lower() == "translation":
        chapter_dir = folder.parent
    else:
        chapter_dir = find_chapter_root(folder) or folder
        if not (chapter_dir / "chapter.json").is_file() and chapter_dir.parent.name.casefold() == "chapters":
            chapter_dir = folder
    legacy_translation_dir = chapter_dir / "translation"
    targets: List[Path] = []
    if key == "clean":
        target = chapter_clean_dir(chapter_dir)
        targets = [target]
    elif key == "translated":
        target = chapter_translated_dir(chapter_dir)
        targets = [target]
    else:
        if (
            not legacy_translation_dir.is_dir()
            or legacy_translation_dir.resolve(strict=False) == chapter_dir.resolve(strict=False)
        ):
            raise LibraryError("Legacy-папка translation отсутствует — удалять нечего")
        targets = [legacy_translation_dir]
        for extra in (chapter_clean_dir(chapter_dir), chapter_translated_dir(chapter_dir)):
            try:
                extra.resolve().relative_to(root_path.resolve())
            except (ValueError, OSError):
                continue
            if extra not in targets and extra.is_dir():
                targets.append(extra)
        target = legacy_translation_dir
    for item in targets:
        ensure_within_root(item, root_path)

    if to_trash is None:
        to_trash = _delete_to_trash_setting()
    to_trash = bool(to_trash)

    stats = {"exists": any(item.exists() for item in targets), "files": 0, "bytes": 0}
    for item in targets:
        part = tree_stats(item)
        stats["files"] += int(part["files"])
        stats["bytes"] += int(part["bytes"])
    removed_likely = bool(stats["exists"])
    legacy = (
        translation_legacy_protection(chapter_dir)
        if key == "translation"
        else {"protected": False, "has_input_pages": False, "has_upstream": False}
    )
    protected = bool(legacy.get("protected"))
    canonical_stage = {
        "clean": "translation_clean",
        "translated": "translation_translated",
        "translation": "translation",
    }[key]
    warnings = _stage_delete_warnings(
        None,
        chapter_dir,
        canonical_stage,
        removed_likely=removed_likely,
        to_trash=to_trash,
        root=root_path,
    )
    preview: Dict[str, Any] = {
        "chapter_id": chapter_id,
        "stage": key,
        "label": STAGE_LABELS[canonical_stage],
        "path": str(target),
        "paths": [str(item) for item in targets],
        "removed": removed_likely,
        "present": removed_likely,
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "freed_bytes": int(stats["bytes"]) if not confirm else 0,
        "to_trash": to_trash,
        "legacy_protected": protected,
        "requires_legacy_confirmation": protected,
        "trashed_path": None,
        "warnings": warnings,
    }
    if not confirm:
        return {"dry_run": True, "requires_confirmation": True, "preview": preview}
    if protected and not allow_legacy:
        raise LibraryError(
            "Legacy-глава: исходники перевода есть только в translation. "
            "Для удаления этапа подтвердите операцию отдельно (confirm_legacy)."
        )

    from scanlate.translator.database import db_session
    from scanlate.translator.logger import logger

    freed = {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
    for item in targets:
        part = _delete_path(item, root_path, to_trash=to_trash)
        freed["files"] += int(part["files"])
        freed["bytes"] += int(part["bytes"])
        freed["removed"] = bool(freed["removed"] or part["removed"])
        if part.get("trashed_path") and not freed["trashed_path"]:
            freed["trashed_path"] = part["trashed_path"]
    if key == "clean":
        with db_session() as cur:
            _recalc_after_clean_removed(cur, chapter_id)
            try:
                from scanlate.library.links import sync_canonical_chapter_status_sql

                sync_canonical_chapter_status_sql(cur, chapter_id)
            except Exception:
                pass
        refresh_chapter_sidecar_file(chapter_dir, root_path)
    elif key == "translated":
        with db_session() as cur:
            _recalc_after_translated_removed(cur, chapter_id)
            try:
                from scanlate.library.links import sync_canonical_chapter_status_sql

                sync_canonical_chapter_status_sql(cur, chapter_id)
            except Exception:
                pass
        refresh_chapter_sidecar_file(chapter_dir, root_path)
    else:
        with db_session() as cur:
            cur.execute("DELETE FROM chapter_links WHERE translator_chapter_id = ?", (chapter_id,))
            cur.execute("DELETE FROM translator_chapters WHERE id = ?", (chapter_id,))
        refresh_chapter_sidecar_file(chapter_dir, root_path)
        logger.info("Legacy-папка translation главы %s удалена", chapter_id)

    logger.info(
        "Удалён библиотечный этап перевода '%s' главы %s: файлов %s, байт %s%s",
        key,
        chapter_id,
        freed["files"],
        freed["bytes"],
        f" (в корзине: {freed['trashed_path']})" if freed.get("trashed_path") else "",
    )
    return {
        "dry_run": False,
        "result": {
            **preview,
            "removed": freed["removed"],
            "present": freed["removed"],
            "files": freed["files"],
            "bytes": freed["bytes"],
            "freed_bytes": freed["bytes"],
            "trashed_path": freed.get("trashed_path"),
        },
    }


def translator_path_violations(conn, root: str | Path) -> List[Dict[str, Any]]:
    """Пути переводчика в БД, которые выходят за пределы корня библиотеки."""
    from scanlate.library.core import is_within

    root_path = Path(root).expanduser().resolve(strict=False)
    violations: List[Dict[str, Any]] = []
    checks = [
        (
            "translator_titles",
            "SELECT id, folder_path AS path FROM translator_titles WHERE folder_path IS NOT NULL AND folder_path != ''",
        ),
        (
            "translator_chapters",
            "SELECT id, folder_path AS path FROM translator_chapters WHERE folder_path IS NOT NULL AND folder_path != ''",
        ),
        (
            "pages.file_path",
            "SELECT id, file_path AS path FROM pages WHERE file_path IS NOT NULL AND file_path != ''",
        ),
        (
            "pages.clean_path",
            "SELECT id, clean_path AS path FROM pages WHERE clean_path IS NOT NULL AND clean_path != ''",
        ),
    ]
    for table, query in checks:
        try:
            rows = conn.execute(query).fetchall()
        except Exception:  # noqa: BLE001
            continue
        for row in rows:
            path = row["path"]
            if not is_within(path, root_path):
                violations.append(
                    {
                        "table": table,
                        "id": row["id"],
                        "path": path,
                        "reason": f"Путь вне библиотеки {root_path}",
                    }
                )
    return violations
