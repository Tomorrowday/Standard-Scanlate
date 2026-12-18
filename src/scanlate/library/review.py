"""Вычитка готовых глав (этап ``translated``).

Раздел «Просмотр» показывает только главы, у которых уже есть запечённые
страницы в ``translated/``. Заметки вычитки хранятся рядом с главой в
``review.json`` (atomic JSON), не меняя ``chapter.json`` и не требуя миграции
БД. Ключ страницы — имя файла в ``translated/``: если главу пересобрали или
склеили разворот, устаревшие записи просто игнорируются.
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from scanlate.tracker.errors import NotFoundError
from scanlate.tracker.models import Chapter, Series

from .core import (
    LibraryError,
    chapter_dir_existing,
    ensure_tmp_dir,
    ensure_within_root,
    read_json,
    scan_library,
    write_json_atomic,
)
from .paths import chapter_translated_dir, list_images

REVIEW_FILENAME = "review.json"
PAGE_STATUSES = ("ok", "issue")
CHAPTER_STATUSES = ("new", "in_progress", "done")

_REVIEW_LOCK = threading.RLock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _valid_page_status(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in ("", "unchecked", "none", "clear"):
        return ""
    if text not in PAGE_STATUSES:
        raise LibraryError(f"Неизвестный статус страницы: {value}")
    return text


def _valid_chapter_status(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text not in CHAPTER_STATUSES:
        raise LibraryError(f"Неизвестный статус вычитки: {value}")
    return text


def _normalize_entry(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    status = str(raw.get("status") or "").strip().lower()
    if status not in PAGE_STATUSES:
        status = ""
    comment = raw.get("comment")
    comment = str(comment) if comment is not None else ""
    if not status and not comment.strip():
        return None
    updated_at = raw.get("updated_at")
    return {
        "status": status,
        "comment": comment,
        "updated_at": str(updated_at) if updated_at else None,
    }


def _read_review(chapter_dir: Path, pages: list[Path]) -> dict[str, Any]:
    path = chapter_dir / REVIEW_FILENAME
    raw = read_json(path)
    valid_names = [page.name for page in pages]
    entries: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict) and isinstance(raw.get("pages"), dict):
        raw_pages = raw["pages"]
        for name in valid_names:
            entry = _normalize_entry(raw_pages.get(name))
            if entry is not None:
                entries[name] = entry
    status = "new"
    if isinstance(raw, dict) and raw.get("status"):
        value = str(raw.get("status")).strip().lower()
        if value in CHAPTER_STATUSES:
            status = value
    last_page: int | None = None
    if isinstance(raw, dict) and raw.get("last_page") is not None:
        try:
            candidate = int(raw["last_page"])
        except (TypeError, ValueError):
            candidate = -1
        if 0 <= candidate < len(pages):
            last_page = candidate
    if status == "new" and entries:
        status = "in_progress"
    ok_pages = sum(1 for entry in entries.values() if entry["status"] == "ok")
    reviewed_pages = sum(
        1 for entry in entries.values() if entry["status"] in PAGE_STATUSES
    )
    issue_pages = sum(
        1
        for entry in entries.values()
        if entry["status"] == "issue" or bool(entry["comment"].strip())
    )
    updated_at = None
    if isinstance(raw, dict) and raw.get("updated_at"):
        updated_at = str(raw["updated_at"])
    return {
        "status": status,
        "last_page": last_page,
        "updated_at": updated_at,
        "pages_total": len(pages),
        "reviewed_pages": reviewed_pages,
        "ok_pages": ok_pages,
        "issue_pages": issue_pages,
        "entries": entries,
    }


def _review_summary(review: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": review["status"],
        "last_page": review["last_page"],
        "updated_at": review["updated_at"],
        "pages_total": review["pages_total"],
        "reviewed_pages": review["reviewed_pages"],
        "ok_pages": review["ok_pages"],
        "issue_pages": review["issue_pages"],
    }


def _write_review(
    chapter_dir: Path,
    root: Path,
    pages: list[Path],
    *,
    status: str,
    last_page: int | None,
    entries: dict[str, dict[str, Any]],
) -> None:
    valid_names = [page.name for page in pages]
    valid_set = set(valid_names)
    cleaned_entries: dict[str, dict[str, Any]] = {}
    for name in valid_names:
        entry = entries.get(name)
        if entry is None or name not in valid_set:
            continue
        normalized = _normalize_entry(entry)
        if normalized is not None:
            cleaned_entries[name] = normalized
    payload = {
        "schema_version": 1,
        "updated_at": _now_iso(),
        "status": status,
        "last_page": last_page,
        "pages": cleaned_entries,
    }
    write_json_atomic(
        chapter_dir / REVIEW_FILENAME,
        payload,
        tmp_dir=ensure_tmp_dir(root),
    )


def _resolve_chapter(
    session: Session,
    root: str | Path,
    chapter_id: int,
) -> tuple[Chapter, Series | None, Path, list[Path]]:
    root_path = Path(root).expanduser().resolve(strict=False)
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise NotFoundError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    index = scan_library(root_path)
    chapter_dir = chapter_dir_existing(root_path, chapter, index, session=session)
    if chapter_dir is None or not chapter_dir.is_dir():
        raise NotFoundError("Папка главы не найдена")
    translated = ensure_within_root(chapter_translated_dir(chapter_dir), root_path)
    pages = list_images(translated)
    if not pages:
        raise NotFoundError("В главе нет готовых переведённых страниц (translated)")
    return chapter, series, chapter_dir, pages


def _series_title(series: Series | None, series_id: int) -> str:
    if series is not None:
        title = (series.title_ru or "").strip() or (series.title_original or "").strip()
        if title:
            return title
    return f"Тайтл {series_id}"


def _page_dimensions(path: Path) -> tuple[int, int]:
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:
        return 0, 0


def list_review_chapters(session: Session, root: str | Path) -> list[dict[str, Any]]:
    """Список глав с готовыми страницами translated и сводкой вычитки."""
    root_path = Path(root).expanduser().resolve(strict=False)
    chapters = list(
        session.scalars(
            select(Chapter)
            .options(selectinload(Chapter.series))
            .order_by(Chapter.series_id, Chapter.number, Chapter.id)
        ).all()
    )
    index = scan_library(root_path)
    result: list[dict[str, Any]] = []
    for chapter in chapters:
        chapter_dir = chapter_dir_existing(root_path, chapter, index, session=session)
        if chapter_dir is None or not chapter_dir.is_dir():
            continue
        try:
            translated = ensure_within_root(chapter_translated_dir(chapter_dir), root_path)
        except LibraryError:
            continue
        if not translated.is_dir():
            continue
        pages = list_images(translated)
        if not pages:
            continue
        review = _read_review(chapter_dir, pages)
        series = chapter.series or session.get(Series, chapter.series_id)
        first = pages[0]
        try:
            first_stat = first.stat()
            cover_version = first_stat.st_mtime_ns
        except OSError:
            cover_version = 0
        result.append(
            {
                "chapter_id": chapter.id,
                "series_id": chapter.series_id,
                "series_title": _series_title(series, chapter.series_id),
                "series_title_original": series.title_original if series else None,
                "label": chapter.label,
                "number": chapter.number,
                "title": chapter.title,
                "uid": chapter.uid,
                "folder_path": str(chapter_dir),
                "translated": bool(chapter.translated),
                "published": bool(chapter.published),
                "pages_count": len(pages),
                "cover_version": cover_version,
                "review": _review_summary(review),
            }
        )
    result.sort(
        key=lambda item: (
            str(item["series_title"]).casefold(),
            item["number"] is None,
            item["number"] or 0,
            item["chapter_id"],
        )
    )
    return result


def get_review_chapter(
    session: Session,
    root: str | Path,
    chapter_id: int,
) -> dict[str, Any]:
    """Глава для просмотра: метаданные, страницы и текущая вычитка."""
    root_path = Path(root).expanduser().resolve(strict=False)
    chapter, series, chapter_dir, pages = _resolve_chapter(session, root_path, chapter_id)
    review = _read_review(chapter_dir, pages)
    page_items: list[dict[str, Any]] = []
    for index, page in enumerate(pages):
        try:
            stat = page.stat()
            size = stat.st_size
            mtime_ns = stat.st_mtime_ns
        except OSError:
            size = 0
            mtime_ns = 0
        width, height = _page_dimensions(page)
        page_items.append(
            {
                "index": index,
                "filename": page.name,
                "path": str(page),
                "size": size,
                "mtime_ns": mtime_ns,
                "width": width,
                "height": height,
            }
        )
    return {
        "chapter": {
            "chapter_id": chapter.id,
            "series_id": chapter.series_id,
            "series_title": _series_title(series, chapter.series_id),
            "series_title_original": series.title_original if series else None,
            "label": chapter.label,
            "number": chapter.number,
            "title": chapter.title,
            "uid": chapter.uid,
            "folder_path": str(chapter_dir),
            "translated": bool(chapter.translated),
            "published": bool(chapter.published),
            "pages_count": len(pages),
        },
        "pages": page_items,
        "review": review,
    }


def get_review_page_path(
    session: Session,
    root: str | Path,
    chapter_id: int,
    index: int,
) -> Path:
    """Путь к файлу страницы translated (проверенный внутри корня библиотеки)."""
    root_path = Path(root).expanduser().resolve(strict=False)
    _chapter, _series, _chapter_dir, pages = _resolve_chapter(session, root_path, chapter_id)
    if index < 0 or index >= len(pages):
        raise NotFoundError("Страница не найдена")
    path = ensure_within_root(pages[index], root_path)
    if not path.is_file():
        raise NotFoundError("Файл страницы не найден")
    return path


def get_review_thumb_source(
    session: Session,
    root: str | Path,
    chapter_id: int,
    index: int,
) -> tuple[Path, str, int, int]:
    """Путь страницы и ключ кэша миниатюры (uid/id, mtime, size)."""
    root_path = Path(root).expanduser().resolve(strict=False)
    chapter, _series, _chapter_dir, pages = _resolve_chapter(session, root_path, chapter_id)
    if index < 0 or index >= len(pages):
        raise NotFoundError("Страница не найдена")
    path = ensure_within_root(pages[index], root_path)
    if not path.is_file():
        raise NotFoundError("Файл страницы не найден")
    try:
        stat = path.stat()
    except OSError as exc:
        raise NotFoundError("Файл страницы не найден") from exc
    cache_key = chapter.uid or f"chapter-{chapter.id}"
    return path, cache_key, stat.st_mtime_ns, stat.st_size


def set_page_review(
    session: Session,
    root: str | Path,
    chapter_id: int,
    index: int,
    *,
    status: str | None,
    comment: str | None,
    last_page: int | None = None,
) -> dict[str, Any]:
    """Заменить отметку и заметку вычитки у страницы главы."""
    root_path = Path(root).expanduser().resolve(strict=False)
    page_status = _valid_page_status(status)
    comment_text = "" if comment is None else str(comment)
    with _REVIEW_LOCK:
        _chapter, _series, chapter_dir, pages = _resolve_chapter(
            session, root_path, chapter_id
        )
        if index < 0 or index >= len(pages):
            raise NotFoundError("Страница не найдена")
        filename = pages[index].name
        review = _read_review(chapter_dir, pages)
        entries = {name: dict(entry) for name, entry in review["entries"].items()}
        if page_status or comment_text.strip():
            entries[filename] = {
                "status": page_status,
                "comment": comment_text,
                "updated_at": _now_iso(),
            }
        else:
            entries.pop(filename, None)
        current_status = review["status"]
        chapter_status = current_status
        if current_status == "new":
            chapter_status = "in_progress" if entries else "new"
        elif current_status == "done":
            entry = entries.get(filename)
            if entry and (
                entry["status"] == "issue" or bool(entry["comment"].strip())
            ):
                chapter_status = "in_progress"
        saved_last_page = last_page if last_page is not None else index
        if saved_last_page < 0 or saved_last_page >= len(pages):
            saved_last_page = review["last_page"]
        if saved_last_page is None:
            saved_last_page = index
        _write_review(
            chapter_dir,
            root_path,
            pages,
            status=chapter_status,
            last_page=saved_last_page,
            entries=entries,
        )
        return _read_review(chapter_dir, pages)


def set_chapter_review(
    session: Session,
    root: str | Path,
    chapter_id: int,
    *,
    status: str | None = None,
    last_page: int | None = None,
) -> dict[str, Any]:
    """Обновить статус вычитки главы и/или последнюю открытую страницу."""
    root_path = Path(root).expanduser().resolve(strict=False)
    if status is not None:
        status = _valid_chapter_status(status)
    with _REVIEW_LOCK:
        _chapter, _series, chapter_dir, pages = _resolve_chapter(
            session, root_path, chapter_id
        )
        review = _read_review(chapter_dir, pages)
        chapter_status = status if status is not None else review["status"]
        saved_last_page = review["last_page"]
        if last_page is not None:
            if last_page < 0 or last_page >= len(pages):
                raise LibraryError("Страница вне диапазона главы")
            saved_last_page = last_page
        _write_review(
            chapter_dir,
            root_path,
            pages,
            status=chapter_status,
            last_page=saved_last_page,
            entries=review["entries"],
        )
        return _read_review(chapter_dir, pages)


def reset_chapter_review(
    session: Session,
    root: str | Path,
    chapter_id: int,
) -> dict[str, Any]:
    """Сбросить заметки и статус вычитки главы."""
    root_path = Path(root).expanduser().resolve(strict=False)
    with _REVIEW_LOCK:
        _chapter, _series, chapter_dir, pages = _resolve_chapter(
            session, root_path, chapter_id
        )
        path = chapter_dir / REVIEW_FILENAME
        try:
            if path.is_file():
                path.unlink()
        except OSError as exc:
            raise LibraryError(f"Не удалось удалить {REVIEW_FILENAME}: {exc}") from exc
        return _read_review(chapter_dir, pages)


__all__ = [
    "CHAPTER_STATUSES",
    "PAGE_STATUSES",
    "REVIEW_FILENAME",
    "get_review_chapter",
    "get_review_page_path",
    "get_review_thumb_source",
    "list_review_chapters",
    "reset_chapter_review",
    "set_chapter_review",
    "set_page_review",
]
