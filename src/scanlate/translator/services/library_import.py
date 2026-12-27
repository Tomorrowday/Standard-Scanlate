# services/library_import.py
# Импорт глав и проектов в единую библиотеку: копирование страниц в translation/,
# регистрация в БД переводчика, sidecar-файлы и докатка глав из библиотеки.

from __future__ import annotations

import os
import shutil
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from scanlate.translator.config import natural_sort_key
from scanlate.translator.database import db_session, get_db
from scanlate.translator.logger import logger
from scanlate.translator.services.library_paths import (
    IMAGE_EXTENSIONS,
    LibraryError,
    _norm_key,
    build_chapter_sidecar,
    ensure_in_library,
    library_root,
    new_uid,
    read_json,
    readable_chapter_name,
    sanitize_name,
    unique_dir_name,
    write_json_atomic,
    write_series_sidecar,
)
from scanlate.translator.services.library_canonical import (
    create_translator_chapter,
    create_translator_title,
    sync_title_chapter_labels,
)


def _chapter_display_number(cur, chapter_id: int, fallback: str) -> str:
    row = cur.execute(
        "SELECT chapter_number FROM translator_chapters WHERE id = ?",
        (chapter_id,),
    ).fetchone()
    if row is not None and row["chapter_number"]:
        return str(row["chapter_number"])
    return fallback


def parse_number_safe(value: str) -> Optional[float]:
    import re

    match = re.search(r"(\d+)(?:[._](\d+))?", str(value or ""))
    if not match:
        return None
    try:
        return float(f"{int(match.group(1))}.{match.group(2)}") if match.group(2) else float(int(match.group(1)))
    except ValueError:
        return None


def _translation_images(translation_dir: Path) -> List[Path]:
    if not translation_dir.is_dir():
        return []
    images = [
        p for p in translation_dir.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    images.sort(key=lambda p: natural_sort_key(p.name))
    return images


def _stage_copy(root: Path, chapter_number: str, images: List[Path]) -> Dict[str, Any]:
    """Готовит главу во временной папке в каноническом виде: исходники в raw/.

    Копия исходников в translation/ больше не создаётся: перевод ссылается на
    файлы этапа raw/retouch/upscale напрямую.
    """
    temp_dir = root / ".tmp" / f"import-{uuid.uuid4().hex}"
    raw_tmp = temp_dir / "raw"
    raw_tmp.mkdir(parents=True, exist_ok=False)
    names: List[str] = []
    try:
        for src in images:
            name = src.name
            if name in names:
                raise LibraryError(f"Повторяющееся имя страницы в главе: {name}")
            shutil.copy2(src, raw_tmp / name)
            names.append(name)
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    return {
        "chapter_number": str(chapter_number),
        "uid": new_uid(),
        "temp_dir": temp_dir,
        "names": names,
    }


def _cleanup_staged(prepared: Iterable[Dict[str, Any]]) -> None:
    for item in prepared:
        shutil.rmtree(item["temp_dir"], ignore_errors=True)


def _insert_pages(cur, chapter_id: int, pages_dir: Path, names: List[str]) -> int:
    for index, name in enumerate(names, start=1):
        cur.execute(
            "INSERT INTO pages (chapter_id, page_number, file_path) VALUES (?, ?, ?)",
            (chapter_id, index, str(pages_dir / name)),
        )
    return len(names)


def import_new_project(title_name: str, chapters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Создаёт новую серию в библиотеке и копирует исходники глав в raw/."""
    root = library_root()
    root.mkdir(parents=True, exist_ok=True)
    series_root = root / "series"
    series_root.mkdir(parents=True, exist_ok=True)

    title_uid = new_uid()
    series_dir_name = unique_dir_name(series_root, sanitize_name(title_name))
    series_dir = series_root / series_dir_name
    chapters_dir = series_dir / "chapters"
    used_names: set[str] = set()
    prepared: List[Dict[str, Any]] = []
    created_series = False
    try:
        for chapter in chapters:
            images = [Path(p) for p in chapter.get("images") or []]
            if not images:
                continue
            item = _stage_copy(root, str(chapter.get("chapter_number") or ""), images)
            dir_name = unique_dir_name(
                chapters_dir,
                readable_chapter_name(item["chapter_number"]),
                used_names,
            )
            item["target_dir"] = chapters_dir / dir_name
            prepared.append(item)
        if not prepared:
            raise LibraryError("В папке не найдено изображений")

        with db_session() as cur:
            title_id, _series_id, title_uid = create_translator_title(
                cur, title_name, str(series_dir), title_uid
            )
            series_dir.mkdir(parents=False, exist_ok=False)
            created_series = True
            chapters_dir.mkdir(parents=False, exist_ok=True)
            write_series_sidecar(series_dir, title_uid, title_name, title_id, root=root)

            pages_added = 0
            for item in prepared:
                target_dir: Path = item["target_dir"]
                os.replace(item["temp_dir"], target_dir)
                target_dir.mkdir(parents=True, exist_ok=True)
                raw_dir = target_dir / "raw"
                chapter_id, _canonical_chapter_id, chapter_uid = create_translator_chapter(
                    cur,
                    title_id,
                    item["chapter_number"],
                    str(target_dir),
                    item["uid"],
                )
                pages_added += _insert_pages(cur, chapter_id, raw_dir, item["names"])
                payload = build_chapter_sidecar(
                    target_dir,
                    uid=chapter_uid,
                    series_uid=title_uid,
                    translator_title_id=title_id,
                    translator_chapter_id=chapter_id,
                    chapter_number=_chapter_display_number(
                        cur, chapter_id, item["chapter_number"]
                    ),
                )
                write_json_atomic(target_dir / "chapter.json", payload, root)

        logger.info(
            "Импортирован проект '%s' в библиотеку: глав %s, страниц %s",
            title_name, len(prepared), pages_added,
        )
        return {
            "title_id": title_id,
            "chapters_added": len(prepared),
            "pages_added": pages_added,
        }
    except Exception:
        _cleanup_staged(prepared)
        if created_series and series_dir.exists():
            shutil.rmtree(series_dir, ignore_errors=True)
        raise


def import_new_chapters(title_id: int, chapters: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Добавляет новые главы в существующую библиотечную серию."""
    root = library_root()
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT t.id, t.name, t.folder_path, s.uid AS uid
            FROM translator_titles t
            JOIN series s ON s.id = t.canonical_series_id
            WHERE t.id = ?
            """,
            (title_id,),
        ).fetchone()
    if not row:
        raise LibraryError("Тайтл не найден")
    with get_db() as conn:
        existing_rows = conn.execute(
            """
            SELECT ch.number, ch.kind, ch.label
            FROM chapters ch
            JOIN translator_titles t ON t.canonical_series_id = ch.series_id
            WHERE t.id = ?
            """,
            (title_id,),
        ).fetchall()
    existing_numbers = {float(r["number"]) for r in existing_rows if r["number"] is not None}
    existing_labels = {str(r["label"] or "").strip().casefold() for r in existing_rows}
    title_name = row["name"]
    series_dir = ensure_in_library(row["folder_path"], root)
    title_uid = row["uid"] or new_uid()
    if not series_dir.exists():
        series_dir.mkdir(parents=True, exist_ok=True)
    chapters_dir = series_dir / "chapters"
    chapters_dir.mkdir(parents=True, exist_ok=True)

    existing_side = read_json(series_dir / "series.json")
    if isinstance(existing_side, dict) and existing_side.get("uid") and existing_side["uid"] != title_uid:
        raise LibraryError(f"series.json принадлежит другой серии: {series_dir}")
    existing_side = existing_side if isinstance(existing_side, dict) else None

    used_names: set[str] = set()
    prepared: List[Dict[str, Any]] = []
    moved_targets: List[Path] = []
    skipped_chapters = 0
    try:
        for chapter in chapters:
            images = [Path(p) for p in chapter.get("images") or []]
            if not images:
                continue
            raw_number = str(chapter.get("chapter_number") or "")
            try:
                parsed_number = float(raw_number.replace(",", "."))
            except (TypeError, ValueError):
                parsed_number = parse_number_safe(raw_number)
            if parsed_number is not None and parsed_number in existing_numbers:
                skipped_chapters += 1
                continue
            if raw_number.strip().casefold() in existing_labels:
                skipped_chapters += 1
                continue
            item = _stage_copy(root, raw_number, images)
            dir_name = unique_dir_name(
                chapters_dir,
                readable_chapter_name(item["chapter_number"]),
                used_names,
            )
            if (chapters_dir / dir_name).exists():
                # Глава с такой папкой уже есть — не дублируем при повторном запуске.
                _cleanup_staged([item])
                skipped_chapters += 1
                continue
            item["target_dir"] = chapters_dir / dir_name
            prepared.append(item)
        if not prepared and skipped_chapters:
            return {"chapters_added": 0, "pages_added": 0, "skipped_chapters": skipped_chapters}
        if not prepared:
            raise LibraryError("В папке не найдено изображений")

        with db_session() as cur:
            if row["uid"] != title_uid:
                cur.execute(
                    "UPDATE series SET uid = ? WHERE id = (SELECT canonical_series_id FROM translator_titles WHERE id = ?)",
                    (title_uid, title_id),
                )
            write_series_sidecar(
                series_dir, title_uid, title_name, title_id, root=root, existing=existing_side
            )
            pages_added = 0
            for item in prepared:
                target_dir: Path = item["target_dir"]
                os.replace(item["temp_dir"], target_dir)
                target_dir.mkdir(parents=True, exist_ok=True)
                raw_dir = target_dir / "raw"
                moved_targets.append(target_dir)
                chapter_id, _canonical_chapter_id, chapter_uid = create_translator_chapter(
                    cur,
                    title_id,
                    item["chapter_number"],
                    str(target_dir),
                    item["uid"],
                )
                pages_added += _insert_pages(cur, chapter_id, raw_dir, item["names"])
                payload = build_chapter_sidecar(
                    target_dir,
                    uid=chapter_uid,
                    series_uid=title_uid,
                    translator_title_id=title_id,
                    translator_chapter_id=chapter_id,
                    chapter_number=_chapter_display_number(
                        cur, chapter_id, item["chapter_number"]
                    ),
                )
                write_json_atomic(target_dir / "chapter.json", payload, root)
        return {
            "chapters_added": len(prepared),
            "pages_added": pages_added,
            "skipped_chapters": skipped_chapters,
        }
    except Exception:
        _cleanup_staged(prepared)
        for target in moved_targets:
            shutil.rmtree(target, ignore_errors=True)
        raise


def _discover_library_chapters(series_dir: Path) -> List[Dict[str, Any]]:
    """Находит главы в канонической раскладке (raw/retouch/upscale)
    и legacy-раскладке (страницы прямо в translation/). Ничего не перемещает."""
    from scanlate.library.paths import chapter_source_pages

    chapters_dir = series_dir / "chapters"
    if not chapters_dir.is_dir():
        return []
    result: List[Dict[str, Any]] = []
    chapter_dirs = sorted(
        (p for p in chapters_dir.iterdir() if p.is_dir()),
        key=lambda p: natural_sort_key(p.name),
    )
    for cdir in chapter_dirs:
        source_stage, source_dir, images = chapter_source_pages(cdir)
        if not images or source_dir is None:
            continue
        sidecar = read_json(cdir / "chapter.json")
        sidecar_dict = sidecar if isinstance(sidecar, dict) else None
        uid = (sidecar_dict or {}).get("uid") or new_uid()
        raw_number = (sidecar_dict or {}).get("chapter_number_raw")
        if not raw_number:
            raw_number = (sidecar_dict or {}).get("label")
        if not raw_number:
            raw_number = (sidecar_dict or {}).get("number")
        if raw_number is None or str(raw_number).strip() == "":
            raw_number = cdir.name
        result.append(
            {
                "chapter_dir": cdir,
                "folder_path": cdir,
                "source_stage": source_stage,
                "source_dir": source_dir,
                "uid": uid,
                "sidecar": sidecar_dict,
                "chapter_number": str(raw_number),
                "images": images,
                "names": [p.name for p in images],
            }
        )
    return result


def import_library_series(folder: str | Path, title_name: Optional[str] = None) -> Dict[str, Any]:
    """Регистрирует уже существующую папку серии внутри библиотеки без копирования."""
    root = library_root()
    series_root = root / "series"
    series_dir = Path(folder).expanduser().resolve(strict=False)
    if not series_dir.is_dir():
        raise LibraryError("Папка не найдена или путь указан неверно")
    if _norm_key(series_dir.parent) != _norm_key(series_root):
        raise LibraryError(
            f"Папка должна быть папкой серии внутри библиотеки ({series_root}\\<серия>)"
        )
    series_side = read_json(series_dir / "series.json")
    series_side_dict = series_side if isinstance(series_side, dict) else None
    uid = (series_side_dict or {}).get("uid") or new_uid()
    name = title_name or (series_side_dict or {}).get("name") or series_dir.name
    chapters = _discover_library_chapters(series_dir)
    if not chapters:
        raise LibraryError("В папке не найдено изображений")
    try:
        with db_session() as cur:
            title_id, _series_id, uid = create_translator_title(
                cur, name, str(series_dir), uid
            )
            write_series_sidecar(
                series_dir, uid, name, title_id, root=root, existing=series_side_dict
            )
            pages_added = 0
            for item in chapters:
                item["chapter_dir"].mkdir(parents=True, exist_ok=True)
                chapter_id, _canonical_chapter_id, chapter_uid = create_translator_chapter(
                    cur,
                    title_id,
                    item["chapter_number"],
                    str(item["chapter_dir"]),
                    item["uid"],
                )
                pages_added += _insert_pages(
                    cur, chapter_id, item["source_dir"], item["names"]
                )
                payload = build_chapter_sidecar(
                    item["chapter_dir"],
                    uid=chapter_uid,
                    series_uid=uid,
                    translator_title_id=title_id,
                    translator_chapter_id=chapter_id,
                    chapter_number=_chapter_display_number(
                        cur, chapter_id, item["chapter_number"]
                    ),
                    existing=item["sidecar"],
                )
                write_json_atomic(item["chapter_dir"] / "chapter.json", payload, root)
        return {
            "title_id": title_id,
            "chapters_added": len(chapters),
            "pages_added": pages_added,
            "skipped_chapters": 0,
        }
    except Exception:
        raise


def rescan_library_project(title_id: int) -> Dict[str, Any]:
    """Докатывает в БД новые главы, появившиеся в библиотечной папке серии."""
    root = library_root()
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT t.id, t.name, t.folder_path, s.uid AS uid
            FROM translator_titles t
            JOIN series s ON s.id = t.canonical_series_id
            WHERE t.id = ?
            """,
            (title_id,),
        ).fetchone()
        if not row:
            raise LibraryError("Тайтл не найден")
        existing_rows = conn.execute(
            """
            SELECT tc.folder_path, ch.uid AS uid
            FROM translator_chapters tc
            LEFT JOIN chapters ch ON ch.id = tc.canonical_chapter_id
            WHERE tc.title_id = ?
            """,
            (title_id,),
        ).fetchall()
    series_dir = ensure_in_library(row["folder_path"], root)
    if not series_dir.is_dir():
        raise LibraryError(f"Корневая папка тайтла не найдена: {series_dir}")
    title_uid = row["uid"] or new_uid()
    existing_paths = {
        _norm_key(r["folder_path"]) for r in existing_rows if r["folder_path"]
    }
    existing_uids = {str(r["uid"]) for r in existing_rows if r["uid"]}
    found = _discover_library_chapters(series_dir)
    new_chapters = [
        item
        for item in found
        if _norm_key(item["chapter_dir"]) not in existing_paths
        and _norm_key(item["chapter_dir"] / "translation") not in existing_paths
        and str(item["uid"]) not in existing_uids
    ]
    skipped = len(found) - len(new_chapters)
    pages_added = 0
    series_side_dict = None
    if new_chapters:
        series_side = read_json(series_dir / "series.json")
        series_side_dict = series_side if isinstance(series_side, dict) else None
        if isinstance(series_side_dict, dict) and series_side_dict.get("uid") and series_side_dict["uid"] != title_uid:
            raise LibraryError(f"series.json принадлежит другой серии: {series_dir}")
    with db_session() as cur:
        if new_chapters:
            if row["uid"] != title_uid:
                cur.execute(
                    "UPDATE series SET uid = ? WHERE id = (SELECT canonical_series_id FROM translator_titles WHERE id = ?)",
                    (title_uid, title_id),
                )
            write_series_sidecar(
                series_dir, title_uid, row["name"], title_id, root=root, existing=series_side_dict
            )
            for item in new_chapters:
                item["chapter_dir"].mkdir(parents=True, exist_ok=True)
                chapter_id, _canonical_chapter_id, chapter_uid = create_translator_chapter(
                    cur,
                    title_id,
                    item["chapter_number"],
                    str(item["chapter_dir"]),
                    item["uid"],
                )
                pages_added += _insert_pages(
                    cur, chapter_id, item["source_dir"], item["names"]
                )
                payload = build_chapter_sidecar(
                    item["chapter_dir"],
                    uid=chapter_uid,
                    series_uid=title_uid,
                    translator_title_id=title_id,
                    translator_chapter_id=chapter_id,
                    chapter_number=_chapter_display_number(
                        cur, chapter_id, item["chapter_number"]
                    ),
                    existing=item["sidecar"],
                )
                write_json_atomic(item["chapter_dir"] / "chapter.json", payload, root)
        # Даже если новых глав нет, подтягиваем актуальные канонические имена.
        sync_title_chapter_labels(cur, title_id)
        linked_rows = cur.execute(
            """
            SELECT tc.id AS translator_chapter_id, tc.chapter_number, ch.uid AS uid
            FROM translator_chapters tc
            JOIN chapters ch ON ch.id = tc.canonical_chapter_id
            WHERE tc.title_id = ?
            """,
            (title_id,),
        ).fetchall()
    linked_by_uid = {
        str(r["uid"]): (int(r["translator_chapter_id"]), str(r["chapter_number"]))
        for r in linked_rows
        if r["uid"]
    }
    for item in found:
        uid = str(item["uid"])
        linked = linked_by_uid.get(uid)
        if not linked:
            continue
        translator_chapter_id, display_number = linked
        sidecar = item["sidecar"]
        if (
            isinstance(sidecar, dict)
            and sidecar.get("chapter_number_raw") == display_number
            and sidecar.get("translator_title_id") == title_id
            and sidecar.get("translator_chapter_id") == translator_chapter_id
        ):
            continue
        payload = build_chapter_sidecar(
            item["chapter_dir"],
            uid=uid,
            series_uid=title_uid,
            translator_title_id=title_id,
            translator_chapter_id=translator_chapter_id,
            chapter_number=display_number,
            existing=sidecar,
        )
        write_json_atomic(item["chapter_dir"] / "chapter.json", payload, root)
    # Сверяем страницы всех глав с файлами на диске: ручные удаления,
    # добавления и замены raw/clean подхватываются этой же кнопкой рескана.
    from scanlate.translator.services.library_sync import reconcile_title_pages

    pages_result = reconcile_title_pages(title_id)
    return {
        "added_chapters": len(new_chapters),
        "added_pages": pages_added + pages_result["added_pages"],
        "removed_pages": pages_result["removed_pages"],
        "updated_pages": pages_result["updated_pages"],
        "orphan_files": pages_result["orphan_files"],
        "warnings": pages_result["warnings"],
        "skipped_chapters": skipped,
    }
