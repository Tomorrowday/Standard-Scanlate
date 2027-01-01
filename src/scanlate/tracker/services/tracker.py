from __future__ import annotations

import calendar
import re
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from statistics import median
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..errors import AppError, ConflictError, NotFoundError
from ..models import Chapter, CheckRun, Job, Series, today_local, utcnow
from ..parsing import (
    PLATFORM_NAMES,
    clean_space,
    detect_platform,
    make_manual_label,
    normalize_chapter_label,
    normalize_source_url,
)
from ..schemas import ChapterCreate, ChapterUpdate, SeriesCreate, SeriesUpdate

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}


# --------------------------------------------------------------------------- #
# Сериализация
# --------------------------------------------------------------------------- ##

def _site_forecast(series: Series) -> dict[str, Any] | None:
    regular = [
        c
        for c in series.chapters
        if c.kind == "regular"
        and c.released
        and c.number is not None
        and c.released_at is not None
        and c.released_at <= today_local()
    ]
    if len(regular) < 2:
        return None
    ordered = sorted(regular, key=lambda c: (c.number or 0.0, c.released_at or date.min))
    intervals = [
        (later.released_at - earlier.released_at).days
        for earlier, later in zip(ordered, ordered[1:])
        if earlier.released_at and later.released_at and (later.released_at - earlier.released_at).days > 0
    ]
    if not intervals:
        return None
    recent = intervals[-8:]
    middle = int(median(recent))
    low = sorted(recent)[len(recent) // 4]
    high = sorted(recent)[(3 * len(recent)) // 4]
    last_date = max(c.released_at for c in regular if c.released_at)
    # После долгой паузы не показываем прогноз в прошлом.
    base = max(last_date, today_local() - timedelta(days=1))
    confidence = "high" if len(recent) >= 5 else ("medium" if len(recent) >= 3 else "low")
    return {
        "date": base + timedelta(days=middle),
        "range_start": max(today_local(), base + timedelta(days=low)),
        "range_end": base + timedelta(days=max(high, middle)),
        "interval_days": middle,
        "intervals_used": len(recent),
        "confidence": confidence,
    }


def next_release_info(series: Series) -> dict[str, Any] | None:
    # У завершённого тайтла следующей главы не будет — прогноз не нужен.
    if series.status == "completed":
        return None
    if series.next_release_date:
        return {
            "date": series.next_release_date,
            "source": "manual",
            "range_start": None,
            "range_end": None,
            "confidence": "manual",
            "note": None,
        }
    if series.next_release_announced_date:
        return {
            "date": series.next_release_announced_date,
            "source": "announced",
            "range_start": None,
            "range_end": None,
            "confidence": "announced",
            "note": series.next_release_announcement,
        }
    forecast = _site_forecast(series)
    if forecast:
        forecast["source"] = "forecast"
        forecast["note"] = None
        return forecast
    return None


def effective_next_date(series: Series) -> date | None:
    info = next_release_info(series)
    return info["date"] if info else None


def _is_regular_chapter(chapter: Chapter) -> bool:
    return chapter.kind == "regular" and chapter.number is not None


def ordered_chapters(chapters: Iterable[Chapter], *, reverse: bool = False) -> list[Chapter]:
    """Главы в порядке чтения: обычные по номеру, спецвыпуски по дате выхода.

    Спецглавы больше не сваливаются в конец списка: каждая встаёт между
    обычными главами примерно там, где она вышла по дате релиза. Если дата
    релиза у спецглавы не указана — она остаётся в конце. При совпадении даты
    с обычной главой спецглава идёт перед ней (в обратном порядке таблицы —
    ниже неё), чтобы не ломать привычную сортировку при одинаковых датах.
    """
    items = list(chapters)
    regulars = sorted(
        (c for c in items if _is_regular_chapter(c)),
        key=lambda c: (
            float(c.number or 0.0),
            c.released_at or date.max,
            c.id or 0,
        ),
    )
    specials = [c for c in items if not _is_regular_chapter(c)]
    keyed: list[tuple[tuple[Any, ...], Chapter]] = []
    for chapter in regulars:
        keyed.append(
            (
                (
                    float(chapter.number or 0.0),
                    1,
                    chapter.released_at or date.max,
                    chapter.id or 0,
                ),
                chapter,
            )
        )
    for chapter in specials:
        if chapter.released_at is not None:
            anchor: float | None = None
            for regular in regulars:
                if regular.released_at is not None and regular.released_at >= chapter.released_at:
                    anchor = float(regular.number or 0.0)
                    break
            if anchor is None:
                key = (float("inf"), 0, chapter.released_at, chapter.id or 0)
            else:
                key = (anchor, 0, chapter.released_at, chapter.id or 0)
        else:
            key = (float("inf"), 2, date.max, chapter.id or 0)
        keyed.append((key, chapter))
    keyed.sort(key=lambda pair: pair[0])
    result = [chapter for _key, chapter in keyed]
    if reverse:
        result.reverse()
    return result


def chapter_sort_key(chapter: Chapter) -> tuple[Any, ...]:
    # Совместимость для одиночных ключей (без контекста остальных глав).
    return (
        1 if _is_regular_chapter(chapter) else 0,
        float(chapter.number) if chapter.number is not None else 0.0,
        chapter.released_at or date.min,
        chapter.id or 0,
    )


def _date_as_utc_datetime(value: date | datetime | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)


def last_activity_at(series: Series) -> datetime | None:
    """Дата последней работы над тайтлом (скачивание, перевод, выкладка, правки)."""
    candidates: list[datetime] = []
    for chapter in series.chapters:
        for value in (
            chapter.updated_at,
            chapter.raw_downloaded_at,
            chapter.downloaded_at,
            chapter.translated_at,
            chapter.published_at,
        ):
            dt = _date_as_utc_datetime(value)
            if dt is not None:
                candidates.append(dt)
    if not candidates:
        return _date_as_utc_datetime(series.updated_at) or _date_as_utc_datetime(series.created_at)
    return max(candidates)


def serialize_chapter(chapter: Chapter) -> dict[str, Any]:
    return {
        "id": chapter.id,
        "uid": chapter.uid,
        "series_id": chapter.series_id,
        "external_id": chapter.external_id,
        "number": chapter.number,
        "label": chapter.label,
        "title": chapter.title,
        "kind": chapter.kind,
        "official_url": chapter.official_url,
        "fallback_url": chapter.fallback_url,
        "released": chapter.released,
        "released_at": chapter.released_at,
        "first_seen_at": chapter.first_seen_at,
        "downloaded": chapter.downloaded,
        "downloaded_at": chapter.downloaded_at,
        "translated": chapter.translated,
        "translated_at": chapter.translated_at,
        "published": chapter.published,
        "published_at": chapter.published_at,
        "published_note": chapter.published_note,
        "access_status": chapter.access_status,
        "raw_status": chapter.raw_status,
        "raw_path": chapter.raw_path,
        "raw_pages": chapter.raw_pages,
        "raw_downloaded_at": chapter.raw_downloaded_at,
        "raw_source": chapter.raw_source,
        "raw_error": chapter.raw_error,
        "created_at": chapter.created_at,
        "updated_at": chapter.updated_at,
    }


def serialize_series_summary(series: Series) -> dict[str, Any]:
    chapters = series.chapters
    released_chapters = [c for c in chapters if c.released]
    ordered_released = ordered_chapters(released_chapters)
    latest_chapter = ordered_released[-1] if ordered_released else None
    release_dates = [c.released_at for c in released_chapters if c.released_at is not None]
    latest_release_at = max(release_dates) if release_dates else None
    return {
        "id": series.id,
        "uid": series.uid,
        "title_original": series.title_original,
        "title_ru": series.title_ru,
        "platform": series.platform,
        "platform_name": PLATFORM_NAMES.get(series.platform, series.platform),
        "source_url": series.source_url,
        "alternate_source_url": series.alternate_source_url,
        "alternate_platform": series.alternate_platform,
        "alternate_platform_name": (
            PLATFORM_NAMES.get(series.alternate_platform, series.alternate_platform)
            if series.alternate_platform
            else None
        ),
        "cover_url": series.cover_url,
        "status": series.status,
        "is_tracked": series.is_tracked,
        "auto_download_new": bool(series.auto_download_new),
        "archived": bool(series.archived),
        "sort_order": int(series.sort_order or 0),
        "lib_url": series.lib_url,
        "shikimori_url": series.shikimori_url,
        "next_release": next_release_info(series),
        "next_release_date": series.next_release_date,
        "update_schedule": series.update_schedule,
        "last_checked_at": series.last_checked_at,
        "last_check_status": series.last_check_status,
        "last_check_error": series.last_check_error,
        "chapters_total": len(chapters),
        "chapters_released": sum(1 for c in chapters if c.released),
        "chapters_downloaded": sum(1 for c in chapters if c.downloaded),
        "chapters_translated": sum(1 for c in chapters if c.translated),
        "chapters_published": sum(1 for c in chapters if c.published),
        "chapters_awaiting_translation": sum(1 for c in chapters if c.released and not c.translated),
        "chapters_awaiting_publish": sum(1 for c in chapters if c.translated and not c.published),
        "latest_chapter": serialize_chapter(latest_chapter) if latest_chapter is not None else None,
        "latest_release_at": latest_release_at,
        "last_activity_at": last_activity_at(series),
        "created_at": series.created_at,
        "updated_at": series.updated_at,
    }


def serialize_series_detail(series: Series) -> dict[str, Any]:
    data = serialize_series_summary(series)
    chapters = ordered_chapters((c for c in series.chapters if c.released), reverse=True)
    data.update(
        {
            "title_original": series.title_original,
            "title_ru": series.title_ru,
            "description": series.description,
            "notes": series.notes,
            "next_release_announced_date": series.next_release_announced_date,
            "next_release_announcement": series.next_release_announcement,
            "next_release_announced_at": series.next_release_announced_at,
            "update_schedule": series.update_schedule,
            "check_interval_minutes": series.check_interval_minutes,
            "auto_download_new": bool(series.auto_download_new),
            "chapters": [serialize_chapter(c) for c in chapters],
        }
    )
    return data


# --------------------------------------------------------------------------- #
# Тайтлы
# --------------------------------------------------------------------------- ##

def list_series(session: Session) -> list[Series]:
    return list(session.scalars(select(Series).order_by(Series.id)).all())


def get_series(session: Session, series_id: int) -> Series:
    series = session.get(Series, series_id)
    if series is None:
        raise NotFoundError("Тайтл не найден")
    return series


def get_series_by_url(session: Session, source_url: str) -> Series | None:
    return session.scalar(select(Series).where(Series.source_url == source_url))


def create_series(session: Session, payload: SeriesCreate) -> Series:
    platform = payload.platform or detect_platform(payload.source_url)
    source_url = normalize_source_url(payload.source_url, platform)
    if get_series_by_url(session, source_url) is not None:
        raise ConflictError("Тайтл с такой ссылкой уже есть")
    alternate_platform = None
    alternate_source_url = None
    if payload.alternate_source_url:
        alternate_platform = payload.alternate_platform or detect_platform(payload.alternate_source_url)
        alternate_source_url = normalize_source_url(payload.alternate_source_url, alternate_platform)
        if alternate_source_url == source_url:
            raise ConflictError("Дополнительный источник совпадает с основным")
    max_sort_order = session.scalar(select(func.max(Series.sort_order))) or 0
    series = Series(
        uid=str(uuid.uuid4()),
        title_original=clean_space(payload.title_original),
        title_ru=clean_space(payload.title_ru) or None,
        platform=platform,
        source_url=source_url,
        alternate_source_url=alternate_source_url,
        alternate_platform=alternate_platform,
        cover_url=payload.cover_url,
        description=payload.description,
        notes=payload.notes,
        status=payload.status,
        is_tracked=payload.is_tracked,
        auto_download_new=payload.auto_download_new,
        archived=payload.archived,
        sort_order=int(max_sort_order) + 1,
        lib_url=payload.lib_url,
        shikimori_url=payload.shikimori_url,
        next_release_date=payload.next_release_date,
        check_interval_minutes=payload.check_interval_minutes,
    )
    session.add(series)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError("Тайтл с такой ссылкой уже есть") from exc
    return series


def update_series(session: Session, series: Series, payload: SeriesUpdate) -> Series:
    fields = payload.model_fields_set
    if "source_url" in fields and payload.source_url:
        platform = payload.platform or series.platform or detect_platform(payload.source_url)
        new_url = normalize_source_url(payload.source_url, platform)
        existing = get_series_by_url(session, new_url)
        if existing is not None and existing.id != series.id:
            raise ConflictError("Тайтл с такой ссылкой уже есть")
        if new_url != series.source_url:
            series.source_url = new_url
            series.next_release_announced_date = None
            series.next_release_announcement = None
            series.next_release_announced_at = None
            series.last_checked_at = None
            series.last_check_status = None
            series.last_check_error = None
            series.release_poll_date = None
            series.release_poll_started_at = None
    if "platform" in fields and payload.platform:
        series.platform = payload.platform
    alternate_fields_set = "alternate_source_url" in fields or "alternate_platform" in fields
    if alternate_fields_set:
        alternate_url = (
            payload.alternate_source_url
            if "alternate_source_url" in fields
            else series.alternate_source_url
        )
        if not alternate_url:
            series.alternate_source_url = None
            series.alternate_platform = None
        else:
            if "alternate_source_url" in fields and payload.alternate_source_url:
                alternate_platform = payload.alternate_platform or detect_platform(payload.alternate_source_url)
                normalized = normalize_source_url(payload.alternate_source_url, alternate_platform)
            else:
                alternate_platform = payload.alternate_platform or series.alternate_platform or detect_platform(alternate_url)
                normalized = normalize_source_url(alternate_url, alternate_platform)
            if normalized == series.source_url:
                raise ConflictError("Дополнительный источник совпадает с основным")
            series.alternate_source_url = normalized
            series.alternate_platform = alternate_platform
    if "title_original" in fields and payload.title_original is not None:
        value = clean_space(payload.title_original)
        if not value:
            raise AppError("Оригинальное название не может быть пустым")
        series.title_original = value
    old_next_release_date = series.next_release_date
    for field in (
        "title_ru",
        "cover_url",
        "description",
        "notes",
        "next_release_date",
        "status",
        "is_tracked",
        "auto_download_new",
        "archived",
        "lib_url",
        "shikimori_url",
        "check_interval_minutes",
    ):
        if field in fields:
            value = getattr(payload, field)
            if field in ("auto_download_new", "archived") and value is None:
                continue
            setattr(series, field, value)
    if "next_release_date" in fields and series.next_release_date != old_next_release_date:
        series.release_poll_date = None
        series.release_poll_started_at = None
    if series.title_ru is not None:
        series.title_ru = clean_space(series.title_ru) or None
    if "description" in fields:
        # Синопсис — общее поле тайтла: синхронизируем с записью переводчика.
        try:
            from sqlalchemy import text

            session.execute(
                text(
                    "UPDATE translator_titles SET description = :value "
                    "WHERE canonical_series_id = :series_id"
                ),
                {"value": series.description or "", "series_id": series.id},
            )
        except Exception:
            pass
    return series


def delete_series(session: Session, series_id: int) -> None:
    series = get_series(session, series_id)
    session.delete(series)


def reorder_series(session: Session, ordered_ids: list[int]) -> None:
    """Сохраняет пользовательский порядок тайтлов (остальные идут следом)."""
    rows = list(session.scalars(select(Series).order_by(Series.sort_order, Series.id)).all())
    by_id = {int(item.id): item for item in rows}
    seen: set[int] = set()
    position = 0
    for raw_id in ordered_ids:
        series_id = int(raw_id)
        if series_id in seen or series_id not in by_id:
            continue
        by_id[series_id].sort_order = position
        position += 1
        seen.add(series_id)
    remaining = sorted(
        (item for item in rows if int(item.id) not in seen),
        key=lambda item: (int(item.sort_order or 0), int(item.id)),
    )
    for item in remaining:
        item.sort_order = position
        position += 1
    session.flush()


def dismiss_check_error(session: Session, series_id: int) -> Series:
    """Скрывает сообщение об ошибке проверки, не удаляя тайтл и историю проверок."""
    series = get_series(session, series_id)
    series.last_check_status = None
    series.last_check_error = None
    session.flush()
    return series


# --------------------------------------------------------------------------- #
# Главы
# --------------------------------------------------------------------------- ##

def get_chapter(session: Session, chapter_id: int) -> Chapter:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise NotFoundError("Глава не найдена")
    return chapter


def _find_duplicate_chapter(
    session: Session, series_id: int, number: float | None, kind: str, exclude_id: int | None = None
) -> Chapter | None:
    if number is None:
        return None
    query = select(Chapter).where(
        Chapter.series_id == series_id,
        Chapter.kind == kind,
        func.abs(Chapter.number - number) < 0.000001,
    )
    if exclude_id is not None:
        query = query.where(Chapter.id != exclude_id)
    return session.scalar(query)


def create_chapter(session: Session, series_id: int, payload: ChapterCreate) -> Chapter:
    get_series(session, series_id)
    number = payload.number
    kind = "regular" if number is not None else "special"
    if _find_duplicate_chapter(session, series_id, number, kind):
        raise ConflictError(f"Глава {number:g} уже есть в этом тайтле")
    title = clean_space(payload.title) or None
    label = normalize_chapter_label(payload.label or "") or make_manual_label(number, title)
    today = today_local()
    # Отметка более позднего этапа автоматически проставляет предыдущие.
    published = bool(payload.published)
    translated = bool(payload.translated) or published
    downloaded = bool(payload.downloaded) or translated
    released = bool(payload.released) or downloaded
    chapter = Chapter(
        uid=str(uuid.uuid4()),
        series_id=series_id,
        number=number,
        label=label,
        title=title,
        kind=kind,
        official_url=(payload.official_url or "").strip() or None,
        released=released,
        released_at=(payload.released_at or today) if released else None,
        downloaded=downloaded,
        downloaded_at=today if downloaded else None,
        translated=translated,
        translated_at=today if translated else None,
        published=published,
        published_at=today if published else None,
        published_note=clean_space(payload.published_note) or None,
        access_status="unknown",
        first_seen_at=utcnow(),
    )
    session.add(chapter)
    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError("Такая глава уже есть в этом тайтле") from exc
    return chapter


def update_chapter(session: Session, chapter: Chapter, payload: ChapterUpdate) -> Chapter:
    fields = payload.model_fields_set
    today = today_local()

    number_was_set = "number" in fields
    if number_was_set:
        chapter.number = payload.number
    if "kind" in fields and payload.kind is not None:
        chapter.kind = payload.kind
    elif number_was_set:
        chapter.kind = "regular" if chapter.number is not None else "special"

    if "title" in fields:
        chapter.title = clean_space(payload.title) or None
    if "label" in fields:
        label = normalize_chapter_label(payload.label or "")
        chapter.label = label or make_manual_label(chapter.number, chapter.title)
    if "official_url" in fields:
        pass  # official_url намеренно не редактируется через этот API

    duplicate = _find_duplicate_chapter(session, chapter.series_id, chapter.number, chapter.kind, chapter.id)
    if duplicate is not None:
        raise ConflictError(
            f"Глава {chapter.number:g} уже есть в этом тайтле (id {duplicate.id})"
        )

    milestones = (
        ("released", "released_at"),
        ("downloaded", "downloaded_at"),
        ("translated", "translated_at"),
        ("published", "published_at"),
    )
    highest_checked = -1
    for index, (flag, date_field) in enumerate(milestones):
        if flag in fields and getattr(payload, flag) is not None:
            value = bool(getattr(payload, flag))
            setattr(chapter, flag, value)
            if value:
                setattr(chapter, date_field, getattr(chapter, date_field) or today)
                highest_checked = max(highest_checked, index)
            else:
                setattr(chapter, date_field, None)
    # При установке галочки этапа все предыдущие этапы отмечаются автоматически.
    if highest_checked >= 0:
        for flag, date_field in milestones[: highest_checked + 1]:
            if not getattr(chapter, flag):
                setattr(chapter, flag, True)
                setattr(chapter, date_field, getattr(chapter, date_field) or today)
    for _flag, date_field in milestones:
        if date_field in fields:
            setattr(chapter, date_field, getattr(payload, date_field))

    if "published_note" in fields:
        chapter.published_note = (payload.published_note or "").strip() or None

    try:
        session.flush()
    except IntegrityError as exc:
        raise ConflictError("Не удалось сохранить главу: возможен дубликат номера") from exc
    return chapter


def delete_chapter(session: Session, chapter: Chapter) -> None:
    session.delete(chapter)


def preview_import(session: Session, text: str) -> list[dict[str, Any]]:
    from ..importer import parse_ongoing_text

    result = []
    for candidate in parse_ongoing_text(text):
        existing = get_series_by_url(session, candidate.source_url)
        result.append(
            {
                "title_original": candidate.title_original,
                "source_url": candidate.source_url,
                "platform": candidate.platform,
                "platform_name": PLATFORM_NAMES.get(candidate.platform, candidate.platform),
                "notes": candidate.notes,
                "date_hint": candidate.date_hint,
                "exists": existing is not None,
                "existing_id": existing.id if existing else None,
            }
        )
    return result


def apply_import(session: Session, text: str) -> tuple[list[Series], list[dict[str, Any]]]:
    from ..importer import parse_ongoing_text

    created: list[Series] = []
    skipped: list[dict[str, Any]] = []
    for candidate in parse_ongoing_text(text):
        existing = get_series_by_url(session, candidate.source_url)
        if existing is not None:
            skipped.append({"source_url": candidate.source_url, "id": existing.id, "title": existing.title_original})
            continue
        series = create_series(
            session,
            SeriesCreate(
                title_original=candidate.title_original,
                source_url=candidate.source_url,
                platform=candidate.platform,  # type: ignore[arg-type]
                notes=candidate.notes,
            ),
        )
        created.append(series)
    return created, skipped


# --------------------------------------------------------------------------- #
# Служебное
# --------------------------------------------------------------------------- ##

def serialize_check_run(run: CheckRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "series_id": run.series_id,
        "checked_at": run.checked_at,
        "ok": run.ok,
        "new_chapters": run.new_chapters,
        "message": run.message,
        "duration_ms": run.duration_ms,
    }


def serialize_job(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "type": job.type,
        "status": job.status,
        "series_id": job.series_id,
        "chapter_id": job.chapter_id,
        "progress": round(job.progress, 1),
        "message": job.message,
        "error": job.error,
        "attempts": job.attempts,
        "created_at": job.created_at,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }


def sha256_file(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_folder_name(text: str, fallback: str = "series", limit: int = 60) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    # Windows не любит имена, оканчивающиеся точкой, и зарезервированные имена.
    if not cleaned:
        cleaned = fallback
    if cleaned.upper() in {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}:
        cleaned = f"_{cleaned}"
    return cleaned[:limit].rstrip(" .") or fallback


def chapter_folder_name(chapter: Chapter) -> str:
    if chapter.number is not None:
        return f"ch{chapter.number:g}".replace(".", "_")
    return f"special-{chapter.id}"


def list_directory_images(path: Path) -> list[Path]:
    if not path.is_dir():
        raise AppError(f"Папка не найдена: {path}")
    files = sorted(
        (p for p in path.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS),
        key=lambda p: p.name.lower(),
    )
    if not files:
        raise AppError("В папке нет файлов изображений")
    return files


def month_bounds(day: date) -> tuple[date, date]:
    last = calendar.monthrange(day.year, day.month)[1]
    return day.replace(day=1), day.replace(day=last)
