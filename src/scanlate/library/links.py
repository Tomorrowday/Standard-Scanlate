"""Связи канонических глав/серий с переводчиком и синхронизация статусов.

Единая точка для:
  * ленивого создания ``translator_titles`` для существующей серии трекера;
  * превращения главы библиотеки в главу переводчика (страницы ссылаются
    на файлы raw/, запись ``translator_chapters``/``pages``/``chapter_links``);
  * синхронизации галочек «Скачано/Переведена» канонической главы по
    фактическому состоянию страниц в редакторе перевода.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scanlate.tracker.models import Chapter, ChapterLink, Series, SeriesLink

from .core import (
    IMAGE_EXTENSIONS,
    ensure_chapter_dir,
    ensure_uid,
    ensure_within_root,
    refresh_chapter_sidecar,
)


def _natural_key(value: str) -> list[tuple[int, Any]]:
    import re

    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", value)
        if part
    ]


def _list_images(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    files = [
        p
        for p in directory.iterdir()
        if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    files.sort(key=lambda p: _natural_key(p.name))
    return files


def _series_dir_for(root: Path, series: Series) -> Path:
    # Папка серии уже могла быть создана библиотекой/томом.
    from .core import scan_library, _resolve_series_dir

    index = scan_library(root)
    return _resolve_series_dir(root, index, series, create=True)


def ensure_translator_title_orm(session: Session, root: Path, series: Series) -> Any:
    """Возвращает (и при необходимости создаёт) translator_titles для серии."""
    from scanlate.translator.models import TranslatorTitle

    ensure_uid(session, series)
    title = session.scalar(
        select(TranslatorTitle).where(TranslatorTitle.canonical_series_id == series.id)
    )
    if title is not None:
        if series.uid:
            link = session.get(SeriesLink, series.uid)
            if link is None:
                link = SeriesLink(
                    series_uid=series.uid,
                    tracker_series_id=series.id,
                    translator_title_id=title.id,
                )
                session.add(link)
                session.flush()
        return title

    series_dir = _series_dir_for(root, series)
    series_dir.mkdir(parents=True, exist_ok=True)
    title = TranslatorTitle(
        canonical_series_id=series.id,
        name=(series.title_ru or series.title_original or f"Серия {series.id}"),
        description=series.description or "",
        folder_path=str(series_dir),
    )
    session.add(title)
    session.flush()
    if series.uid:
        link = session.get(SeriesLink, series.uid)
        if link is None:
            session.add(
                SeriesLink(
                    series_uid=series.uid,
                    tracker_series_id=series.id,
                    translator_title_id=title.id,
                )
            )
            session.flush()
    return title


def _chapter_translation_sources(chapter_dir: Path, source_stage: str | None = None) -> list[Path]:
    """Лучшие готовые страницы главы для входа в перевод.

    При авто-выборе берётся этап с максимальным разрешением (апскейл или
    очищенная ретушь того же разрешения), а не исходный низкий скан.
    Страницы не копируются в отдельную папку: перевод работает с каноническим
    комплектом этапа напрямую, а папка главы в БД указывает на корень главы.
    """
    from .paths import chapter_source_pages, legacy_translation_root_pages

    if source_stage:
        if source_stage in ("raw", "retouch", "upscale"):
            # Ретушь и апскейл теперь живут прямо в raw; для старых глав
            # допускаем fallback на одноимённую legacy-папку.
            files = _list_images(chapter_dir / "raw")
            if files:
                return files
            legacy_dir = chapter_dir / source_stage
            if source_stage != "raw" and legacy_dir.is_dir():
                files = _list_images(legacy_dir)
                if files:
                    return files
        elif source_stage == "translation":
            return legacy_translation_root_pages(chapter_dir)
        else:
            raise ValueError(f"Неизвестный этап-источник для перевода: {source_stage}")

    _stage, _directory, files = chapter_source_pages(chapter_dir)
    if files:
        return files
    return legacy_translation_root_pages(chapter_dir)


def _rebind_translation_pages_to_best_source(
    session: Session,
    chapter: Chapter,
    chapter_dir: Path,
    *,
    source_stage: str | None = None,
) -> int:
    """Переводит уже связанные страницы на лучшие сканы (апскейл/ретушь).

    Пользовательские тексты в БД сохраняются; старый clean_path от скана
    другого разрешения скрывается (пересоздастся при следующем клине).
    Возвращает число обновлённых страниц.
    """
    from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter
    from .paths import clean_path_matches_source, image_area

    tch = session.scalar(
        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
    )
    if tch is None:
        return 0
    pages = list(
        session.scalars(
            select(TranslatorPage)
            .where(TranslatorPage.chapter_id == tch.id)
            .order_by(TranslatorPage.page_number, TranslatorPage.id)
        ).all()
    )
    if not pages:
        return 0
    sources = _chapter_translation_sources(chapter_dir, source_stage=source_stage)
    if not sources or len(sources) != len(pages):
        return 0
    old_paths = [Path(p.file_path) if p.file_path else None for p in pages]
    old_area = 0
    for old in old_paths:
        if old is not None and old.is_file():
            old_area = max(old_area, image_area(old))
    new_area = max((image_area(src) for src in sources), default=0)
    if old_area and new_area < old_area:
        # Не понижаем качество исходников перевода.
        return 0
    changed = 0
    for page, src, old in zip(pages, sources, old_paths):
        if old is not None and old.resolve(strict=False) == src.resolve(strict=False) and page.file_path:
            continue
        page.file_path = str(src)
        if page.clean_path and not clean_path_matches_source(page.clean_path, src):
            page.clean_path = None
        changed += 1
    if changed:
        session.flush()
    return changed


def ensure_translation_for_chapter(
    session: Session,
    root: str | Path,
    chapter_id: int,
    *,
    source_stage: str | None = None,
    source_chapter_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Гарантирует наличие главы и страниц в переводчике для канонической главы.

    Повторный вызов не создаёт вторую связь. Исходные страницы не копируются:
    каждая страница перевода ссылается на канонический файл этапа.
    """
    from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter

    root_path = Path(root).expanduser().resolve(strict=False)
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise LookupError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    if series is None:
        raise LookupError("Тайтл главы не найден")
    title = ensure_translator_title_orm(session, root_path, series)

    def resolve_chapter_dir() -> Path:
        if source_chapter_dir is not None:
            candidate = Path(source_chapter_dir).expanduser()
            if not candidate.is_absolute():
                candidate = root_path / candidate
            try:
                candidate = ensure_within_root(candidate.resolve(strict=False), root_path)
            except Exception:  # noqa: BLE001
                candidate = None
            if candidate is not None and candidate.is_dir():
                return candidate
        return ensure_chapter_dir(session, root_path, chapter, series=series, create=True)

    existing = session.scalar(
        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
    )
    if existing is not None:
        chapter_dir = resolve_chapter_dir()
        if existing.folder_path != str(chapter_dir):
            existing.folder_path = str(chapter_dir)
        desired_number = chapter.label or (
            str(chapter.number) if chapter.number is not None else (chapter.title or "")
        )
        if desired_number and existing.chapter_number != desired_number:
            existing.chapter_number = desired_number
        rebound = _rebind_translation_pages_to_best_source(
            session, chapter, chapter_dir, source_stage=source_stage
        )
        refresh_chapter_sidecar(
            chapter_dir, root=root_path, session=session, chapter=chapter, series=series
        )
        return {
            "translator_title_id": int(title.id),
            "translator_chapter_id": int(existing.id),
            "created": False,
            "rebound_pages": rebound,
        }

    chapter_dir = resolve_chapter_dir()
    sources = _chapter_translation_sources(chapter_dir, source_stage=source_stage)
    if not sources:
        raise ValueError(
            "У главы нет страниц для перевода (нужны страницы в raw)."
        )
    names = [p.name for p in sources]

    number = chapter.number
    chapter_number = chapter.label or (
        str(number) if number is not None else (chapter.title or chapter.label)
    )
    tch = TranslatorChapter(
        canonical_chapter_id=chapter.id,
        title_id=int(title.id),
        chapter_number=str(chapter_number),
        folder_path=str(chapter_dir),
    )
    session.add(tch)
    session.flush()
    for index, src in enumerate(sources, start=1):
        session.add(
            TranslatorPage(
                chapter_id=int(tch.id),
                page_number=index,
                file_path=str(src),
                status="raw",
            )
        )
    if chapter.uid:
        link = session.scalar(
            select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
        )
        if link is None:
            session.add(
                ChapterLink(
                    chapter_uid=chapter.uid,
                    series_uid=series.uid or "",
                    tracker_chapter_id=chapter.id,
                    translator_chapter_id=int(tch.id),
                )
            )
    session.flush()
    refresh_chapter_sidecar(
        chapter_dir, root=root_path, session=session, chapter=chapter, series=series
    )
    return {
        "translator_title_id": int(title.id),
        "translator_chapter_id": int(tch.id),
        "created": True,
        "pages": len(names),
        "source_stage": source_stage or "auto",
    }


def sync_canonical_chapter_status_sql(cur, translator_chapter_id: int) -> None:
    """Обновляет галочки канонической главы по страницам переводчика (sqlite cursor)."""
    row = cur.execute(
        "SELECT canonical_chapter_id FROM translator_chapters WHERE id = ?",
        (translator_chapter_id,),
    ).fetchone()
    if row is None:
        return
    canonical_id = int(row["canonical_chapter_id"])
    pages = cur.execute(
        "SELECT id, status FROM pages WHERE chapter_id = ?", (translator_chapter_id,)
    ).fetchall()
    total = len(pages)
    if total == 0:
        return
    all_done = all(str(p["status"] or "") == "done" for p in pages)
    all_translated = True
    any_progress = all_done
    for page in pages:
        status = str(page["status"] or "")
        if status == "done":
            continue
        blocks = cur.execute(
            "SELECT rus_text FROM text_blocks WHERE page_id = ?", (int(page["id"]),)
        ).fetchall()
        has_rus = any(bool(b["rus_text"] and str(b["rus_text"]).strip()) for b in blocks)
        if has_rus:
            any_progress = True
            continue
        all_translated = False
    from datetime import date

    today_iso = date.today().isoformat()
    cur.execute(
        "UPDATE chapters SET downloaded = 1, downloaded_at = COALESCE(downloaded_at, ?) WHERE id = ?",
        (today_iso, canonical_id),
    )
    if all_translated:
        cur.execute(
            "UPDATE chapters SET translated = 1, translated_at = COALESCE(translated_at, ?) WHERE id = ?",
            (today_iso, canonical_id),
        )
    elif not any_progress:
        cur.execute(
            "UPDATE chapters SET translated = 0, translated_at = NULL WHERE id = ?",
            (canonical_id,),
        )
