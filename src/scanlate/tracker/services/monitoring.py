from __future__ import annotations

import logging
import time
import uuid
from datetime import date
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Chapter, CheckRun, Series, utcnow
from ..parsing import clean_space, is_final_chapter_label, jst_today
from ..sources import AdapterContext, ReleaseInfo, get_adapter
from ..sources.base import CheckResult
from .tracker import get_series

logger = logging.getLogger(__name__)


def _apply_metadata(series: Series, result: CheckResult) -> None:
    meta = result.metadata
    if meta.title_original and not clean_space(series.title_original):
        series.title_original = meta.title_original
    if meta.cover_url:
        series.cover_url = meta.cover_url
    if meta.description and not clean_space(series.description):
        series.description = meta.description
    if meta.update_schedule:
        series.update_schedule = meta.update_schedule

    series.next_release_announced_date = meta.next_release_date
    series.next_release_announcement = clean_space(meta.next_release_announcement)[:500] or None
    series.next_release_announced_at = utcnow() if (meta.next_release_date or meta.next_release_announcement) else None


def _upsert_release(
    session: Session, series: Series, release: ReleaseInfo, today: date, now: Any
) -> tuple[bool, bool, Chapter | None]:
    """Возвращает (создана новая глава, глава стала бесплатной, глава)."""
    chapter: Chapter | None = None
    if release.external_id:
        chapter = session.scalar(
            select(Chapter).where(
                Chapter.series_id == series.id,
                Chapter.external_id == release.external_id,
            )
        )

    by_number: Chapter | None = None
    if release.number is not None:
        by_number = session.scalar(
            select(Chapter).where(
                Chapter.series_id == series.id,
                Chapter.kind == release.kind,
                Chapter.number == release.number,
            )
        )
        # SQLite Float: страхуемся от погрешности представления.
        if by_number is None:
            for candidate in series.chapters:
                if (
                    candidate.kind == release.kind
                    and candidate.number is not None
                    and abs(candidate.number - release.number) < 1e-6
                ):
                    by_number = candidate
                    break

    was_manual_label = False
    if chapter is None and by_number is not None:
        if by_number.external_id in (None, "", release.external_id):
            chapter = by_number
            was_manual_label = chapter.external_id in (None, "")
            chapter.external_id = release.external_id
        else:
            # На сайте две записи с одним номером (например, дубль/бонус) — не плодим копии.
            became_free = (
                by_number.access_status != "free" and release.access_status == "free"
            )
            by_number.access_status = release.access_status
            return False, became_free, by_number

    if chapter is None:
        chapter = Chapter(
            uid=str(uuid.uuid4()),
            series_id=series.id,
            external_id=release.external_id,
            number=release.number,
            label=release.label,
            title=release.title,
            kind=release.kind,
            official_url=release.url,
            released=True,
            released_at=release.published_at or today,
            first_seen_at=now,
            access_status=release.access_status,
            raw_status="none",
        )
        session.add(chapter)
        series.chapters.append(chapter)
        return True, release.access_status == "free", chapter

    was_free = chapter.access_status == "free"
    if not was_manual_label:
        chapter.label = release.label
        chapter.title = release.title
    chapter.official_url = release.url or chapter.official_url
    chapter.released = True
    if release.published_at:
        chapter.released_at = release.published_at
    elif chapter.released_at is None:
        chapter.released_at = today
    chapter.access_status = release.access_status
    chapter.kind = release.kind
    if release.number is None:
        # Убираем временный отрицательный номер после двухфазного перенумерования.
        if chapter.number is not None and chapter.number < 0:
            chapter.number = None
    elif chapter.number != release.number:
        conflict = next(
            (
                c
                for c in series.chapters
                if c.id != chapter.id
                and c.kind == release.kind
                and c.number is not None
                and abs(c.number - release.number) < 1e-6
            ),
            None,
        )
        if conflict is None:
            chapter.number = release.number
    became_free = not was_free and release.access_status == "free"
    return False, became_free, chapter


def apply_check_result(
    session: Session, series: Series, result: CheckResult, *, checked_at: Any | None = None
) -> tuple[int, int, CheckRun]:
    """Применяет результат адаптера. Возвращает (всего получено, создано новых, запись проверки)."""
    now = checked_at or utcnow()
    today = jst_today(now)
    _apply_metadata(series, result)

    # Двухфазное перенумерование: на сайтах вроде ComicWalker у старых глав
    # могли быть сквозные номера, а после исправления парсера им назначаются
    # реальные номера из подписей. Временно уводим такие главы на уникальные
    # отрицательные номера, чтобы не упереться в уникальный индекс при
    # перестановке (например, 47 → 33.01, пока 33 ещё занят другой главой).
    releases_by_external = {
        str(release.external_id): release
        for release in result.releases
        if release.external_id
    }
    if releases_by_external:
        to_renumber = []
        for chapter in list(series.chapters):
            if not chapter.external_id:
                continue
            release = releases_by_external.get(str(chapter.external_id))
            if release is None:
                continue
            if chapter.number != release.number or chapter.kind != release.kind:
                to_renumber.append(chapter)
        if to_renumber:
            temp = -1
            for chapter in to_renumber:
                chapter.number = float(temp)
                temp -= 1
            session.flush()

    added = 0
    auto_download_chapters: list[Chapter] = []
    for release in result.releases:
        is_new, became_free, chapter = _upsert_release(session, series, release, today, now)
        if is_new:
            added += 1
        if (
            series.auto_download_new
            and chapter is not None
            and release.access_status == "free"
            and (is_new or became_free)
            and not chapter.downloaded
            and chapter.raw_status not in ("ready", "queued", "downloading")
        ):
            auto_download_chapters.append(chapter)

    if added > 0:
        series.release_poll_date = None
        series.release_poll_started_at = None

    if any(chapter.released and is_final_chapter_label(chapter.label) for chapter in series.chapters):
        # Финальная глава уже вышла: не доверяем оставшемуся на сайте анонсу
        # «следующая глава» (Pocket и другие площадки могут показывать его
        # ещё неделями) и переводим тайтл в завершённые.
        series.status = "completed"
        series.next_release_announced_date = None
        series.next_release_announcement = None
        series.next_release_announced_at = None
        series.release_poll_date = None
        series.release_poll_started_at = None

    series.last_checked_at = now
    series.last_check_status = "ok"
    series.last_check_error = None
    run = CheckRun(
        series_id=series.id,
        checked_at=now,
        ok=True,
        new_chapters=added,
        message=f"Получено глав: {len(result.releases)}, новых: {added}",
    )
    session.add(run)
    session.flush()
    series._auto_download_candidates = [  # type: ignore[attr-defined]
        chapter.id for chapter in auto_download_chapters if chapter.id is not None
    ]
    return len(result.releases), added, run


def record_check_failure(session: Session, series: Series, error: Exception, duration_ms: int | None = None) -> CheckRun:
    now = utcnow()
    message = f"{type(error).__name__}: {error}"[:2000]
    series.last_checked_at = now
    series.last_check_status = "error"
    series.last_check_error = message
    run = CheckRun(
        series_id=series.id,
        checked_at=now,
        ok=False,
        new_chapters=0,
        message=message,
        duration_ms=duration_ms,
    )
    session.add(run)
    return run


def check_series_now(
    session: Session,
    series_id: int,
    context: AdapterContext,
    progress: Callable[[str], None] | None = None,
) -> CheckRun:
    """Выполняет проверку источника. При ошибке сохраняет её и пробрасывает исключение."""
    series = get_series(session, series_id)
    if progress:
        progress("Проверяем официальный источник…")
    adapter = get_adapter(series.platform)
    started = time.perf_counter()
    try:
        result = adapter.check(series.source_url, context)
        elapsed = int((time.perf_counter() - started) * 1000)
        _, _, run = apply_check_result(session, series, result)
        run.duration_ms = elapsed
        candidate_ids = list(getattr(series, "_auto_download_candidates", []) or [])
        if candidate_ids:
            from .jobs import enqueue_download

            for chapter_id in candidate_ids:
                try:
                    enqueue_download(session, int(chapter_id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Не удалось поставить автоскачивание главы %s: %s",
                        chapter_id,
                        exc,
                    )
        try:
            from ..library import resolve_library_root, sync_series_chapter_sources

            root = resolve_library_root(session, context.config)
            sync_series_chapter_sources(session, root, series)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сверить папки глав тайтла %s: %s", series_id, exc)
        session.commit()
        return run
    except Exception as exc:
        session.rollback()
        duration = int((time.perf_counter() - started) * 1000)
        failed_series = session.get(Series, series_id)
        if failed_series is not None:
            run = record_check_failure(session, failed_series, exc, duration)
            session.commit()
            logger.warning("Проверка тайтла %s не удалась: %s", series_id, exc)
        raise


def serialize_source_check(run: CheckRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "series_id": run.series_id,
        "checked_at": run.checked_at,
        "ok": run.ok,
        "new_chapters": run.new_chapters,
        "message": run.message,
        "duration_ms": run.duration_ms,
    }
