"""Принудительная сверка страниц переводчика с файлами raw/clean на диске.

Решает ситуации ручного вмешательства в библиотеку:
  * страница удалена с диска — запись ``pages`` и её блоки убираются из БД;
  * новый файл в raw/ — добавляется страницей в правильном порядке;
  * файл заменён (в т.ч. с другим расширением) — запись перепривязывается,
    блоки сохраняются;
  * clean/ добавлен или удалён вручную — ``clean_path`` и статус обновляются.

Физически файлы clean/ и translated/ не удаляются: если после удаления
страницы остались производные файлы без исходника, они возвращаются в
``orphan_files`` для предупреждения в UI.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from scanlate.library.paths import (
    KNOWN_STAGE_DIRS,
    chapter_clean_dir,
    chapter_source_pages,
    chapter_translated_dir,
    clean_path_matches_source,
    find_chapter_root,
    list_images,
    page_clean_path,
)
from scanlate.translator.database import db_session, get_db
from scanlate.translator.logger import logger
from scanlate.translator.services.clean_history import clear_clean_history

# Если raw новее clean больше чем на этот допуск, clean считается устаревшим
# клином от старой версии исходника. Допуск покрывает копирование raw+clean
# одной пачкой, когда файлы получают mtime в пределах нескольких секунд.
CLEAN_STALE_TOLERANCE_SECONDS = 5.0


def _path_key(value: Any) -> str:
    if not value:
        return ""
    return os.path.normcase(os.path.abspath(str(value)))


def _looks_like_chapter_dir(path: Path) -> bool:
    if not path.is_dir():
        return False
    return any(
        (path / name).exists()
        for name in (
            "chapter.json",
            "raw",
            "clean",
            "translated",
            "translation",
            "retouch",
            "upscale",
            "final",
        )
    )


def _resolve_chapter_dir(
    folder_path: Optional[str],
    page_rows: List[Any],
) -> Optional[Path]:
    """Находит корень главы по folder_path или путям страниц (canonical/legacy)."""
    candidates: List[Path] = []
    if folder_path:
        candidates.append(Path(folder_path))
    for row in page_rows:
        file_path = row["file_path"]
        if file_path:
            candidates.append(Path(file_path))

    for candidate in candidates:
        if candidate.is_dir():
            root = find_chapter_root(candidate)
            if root is not None and root.is_dir():
                return root
            if _looks_like_chapter_dir(candidate):
                return candidate
            if candidate.name.casefold() in KNOWN_STAGE_DIRS and candidate.parent.is_dir():
                return candidate.parent
            continue

        root = find_chapter_root(candidate)
        if root is not None and root.is_dir():
            return root
        parent = candidate.parent
        if parent.is_dir():
            if parent.name.casefold() in KNOWN_STAGE_DIRS:
                grand = parent.parent
                if grand.is_dir() and _looks_like_chapter_dir(grand):
                    return grand
            if (parent / "chapter.json").is_file():
                return parent
    return None


def resolve_clean_for_source(source_path: Path) -> Optional[str]:
    """Актуальный clean-файл для исходника или None.

    Учитывает существование файла, совпадение разрешения с исходником и
    устаревание clean относительно заменённого raw (по mtime).
    """
    try:
        expected = page_clean_path(source_path)
    except Exception:
        return None
    try:
        if not expected.is_file():
            return None
        if not clean_path_matches_source(expected, source_path):
            return None
        source_mtime = source_path.stat().st_mtime
        clean_mtime = expected.stat().st_mtime
        if source_mtime > clean_mtime + CLEAN_STALE_TOLERANCE_SECONDS:
            return None
    except OSError:
        return None
    return str(expected)


def _chapter_orphan_files(chapter_dir: Path, source_files: List[Path]) -> List[str]:
    """Файлы clean/translated без соответствующей исходной страницы (не удаляются)."""
    source_stems = {p.stem.casefold() for p in source_files}
    result: List[str] = []
    for kind, resolver in (
        ("clean", chapter_clean_dir),
        ("translated", chapter_translated_dir),
    ):
        try:
            directory = resolver(chapter_dir)
        except Exception:
            continue
        if not directory.is_dir():
            continue
        for image in list_images(directory):
            if "_undo_backup" in image.name:
                continue
            if image.stem.casefold() in source_stems:
                continue
            try:
                rel = image.relative_to(chapter_dir).as_posix()
            except ValueError:
                rel = f"{kind}/{image.name}"
            result.append(rel)
    return sorted(dict.fromkeys(result))


def sync_chapter_pages(chapter_id: int) -> Dict[str, Any]:
    """Сверяет страницы одной главы переводчика с файлами на диске."""
    with get_db() as conn:
        chapter = conn.execute(
            """
            SELECT id, title_id, chapter_number, folder_path
            FROM translator_chapters
            WHERE id = ?
            """,
            (chapter_id,),
        ).fetchone()
        if chapter is None:
            raise LookupError(f"Глава не найдена: {chapter_id}")
        page_rows = conn.execute(
            """
            SELECT id, page_number, file_path, clean_path, status
            FROM pages
            WHERE chapter_id = ?
            ORDER BY page_number ASC, id ASC
            """,
            (chapter_id,),
        ).fetchall()

    chapter_label = str(chapter["chapter_number"] or chapter_id)
    result: Dict[str, Any] = {
        "chapter_id": int(chapter_id),
        "chapter_number": chapter_label,
        "added_pages": 0,
        "removed_pages": 0,
        "updated_pages": 0,
        "orphan_files": [],
        "warnings": [],
    }

    chapter_dir = _resolve_chapter_dir(chapter["folder_path"], page_rows)
    if chapter_dir is None or not chapter_dir.is_dir():
        result["warnings"].append(
            f"Глава {chapter_label}: папка на диске не найдена — сверка страниц пропущена"
        )
        return result

    _stage, source_dir, files = chapter_source_pages(chapter_dir)
    if source_dir is None or not files:
        result["warnings"].append(
            f"Глава {chapter_label}: исходные страницы (raw) не найдены — сверка страниц пропущена"
        )
        return result

    # Сопоставление записей БД с файлами: сначала точный путь, затем стем
    # (замена расширения/регистра имени сохраняет страницу и её блоки).
    used_disk: set[Path] = set()
    matched: Dict[int, Path] = {}
    files_by_key = {_path_key(path): path for path in files}
    for row in page_rows:
        page_id = int(row["id"])
        found = files_by_key.get(_path_key(row["file_path"]))
        if found is not None and found not in used_disk:
            matched[page_id] = found
            used_disk.add(found)

    unused_by_stem: Dict[str, List[Path]] = {}
    for path in files:
        if path in used_disk:
            continue
        unused_by_stem.setdefault(path.stem.casefold(), []).append(path)

    for row in page_rows:
        page_id = int(row["id"])
        if page_id in matched:
            continue
        stem = Path(str(row["file_path"] or "")).stem.casefold()
        candidates = [p for p in unused_by_stem.get(stem, []) if p not in used_disk]
        if len(candidates) == 1:
            matched[page_id] = candidates[0]
            used_disk.add(candidates[0])

    rows_by_id = {int(row["id"]): row for row in page_rows}
    row_for_file = {path: rows_by_id[page_id] for page_id, path in matched.items()}
    removed_rows = [row for row in page_rows if int(row["id"]) not in matched]

    added_count = 0
    removed_count = 0
    updated_count = 0

    with db_session() as cur:
        for row in removed_rows:
            page_id = int(row["id"])
            cur.execute("DELETE FROM text_blocks WHERE page_id = ?", (page_id,))
            cur.execute("DELETE FROM pages WHERE id = ?", (page_id,))
            clear_clean_history(page_id)
            removed_count += 1

        for index, source_file in enumerate(files, start=1):
            new_clean = resolve_clean_for_source(source_file)
            existing = row_for_file.get(source_file)

            if existing is None:
                status = "cleaned" if new_clean else "raw"
                cur.execute(
                    """
                    INSERT INTO pages (chapter_id, page_number, file_path, clean_path, status)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (chapter_id, index, str(source_file), new_clean, status),
                )
                added_count += 1
                continue

            page_id = int(existing["id"])
            old_path = str(existing["file_path"] or "")
            old_clean = str(existing["clean_path"] or "") or None
            old_status = str(existing["status"] or "raw")
            old_number = int(existing["page_number"] or 0)

            file_changed = _path_key(old_path) != _path_key(source_file)
            clean_changed = _path_key(old_clean) != _path_key(new_clean)

            blocks_row = cur.execute(
                """
                SELECT COUNT(*) AS cnt,
                       MAX(CASE WHEN TRIM(COALESCE(rus_text, '')) <> '' THEN 1 ELSE 0 END) AS has_rus
                FROM text_blocks
                WHERE page_id = ?
                """,
                (page_id,),
            ).fetchone()
            has_blocks = bool(int(blocks_row["cnt"] or 0))
            has_rus = bool(blocks_row["has_rus"])

            status = old_status
            if clean_changed:
                if new_clean:
                    if status in ("raw", "new", "detected"):
                        status = "cleaned"
                else:
                    if has_rus:
                        status = "translated"
                    elif has_blocks:
                        status = "detected"
                    else:
                        status = "raw"

            cur.execute(
                """
                UPDATE pages
                SET page_number = ?, file_path = ?, clean_path = ?, status = ?
                WHERE id = ?
                """,
                (index, str(source_file), new_clean, status, page_id),
            )

            if file_changed or clean_changed:
                clear_clean_history(page_id)
            if file_changed or clean_changed or status != old_status or old_number != index:
                updated_count += 1

        if added_count or removed_count or updated_count:
            try:
                from scanlate.library.links import sync_canonical_chapter_status_sql

                sync_canonical_chapter_status_sql(cur, int(chapter_id))
            except Exception:
                logger.debug(
                    "Не удалось синхронизировать статус канонической главы %s",
                    chapter_id,
                    exc_info=True,
                )

    result["added_pages"] = added_count
    result["removed_pages"] = removed_count
    result["updated_pages"] = updated_count
    result["orphan_files"] = _chapter_orphan_files(chapter_dir, files)
    if added_count or removed_count or updated_count:
        logger.info(
            "Сверка главы %s: страниц +%s / -%s / обновлено %s, сироток: %s",
            chapter_label,
            added_count,
            removed_count,
            updated_count,
            len(result["orphan_files"]),
        )
    return result


def reconcile_title_pages(title_id: int) -> Dict[str, Any]:
    """Сверяет страницы всех глав тайтла переводчика с диском."""
    with get_db() as conn:
        chapters = conn.execute(
            """
            SELECT id, chapter_number
            FROM translator_chapters
            WHERE title_id = ?
            ORDER BY id ASC
            """,
            (title_id,),
        ).fetchall()

    summary: Dict[str, Any] = {
        "added_pages": 0,
        "removed_pages": 0,
        "updated_pages": 0,
        "orphan_files": [],
        "warnings": [],
    }
    for chapter in chapters:
        chapter_id = int(chapter["id"])
        label = str(chapter["chapter_number"] or chapter_id)
        try:
            chapter_result = sync_chapter_pages(chapter_id)
        except Exception as exc:
            logger.warning("Ошибка сверки страниц главы %s: %s", chapter_id, exc)
            summary["warnings"].append(f"Глава {label}: ошибка сверки — {exc}")
            continue
        summary["added_pages"] += chapter_result["added_pages"]
        summary["removed_pages"] += chapter_result["removed_pages"]
        summary["updated_pages"] += chapter_result["updated_pages"]
        for orphan in chapter_result["orphan_files"]:
            summary["orphan_files"].append(f"Глава {label}: {orphan}")
        summary["warnings"].extend(chapter_result["warnings"])
    return summary
