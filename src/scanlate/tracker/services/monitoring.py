from __future__ import annotations

import logging
import time
import uuid
from datetime import date
from typing import Any, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Chapter, ChapterLink, CheckRun, Series, StageState, utcnow
from ..parsing import (
    clean_space,
    detect_platform,
    is_final_chapter_label,
    jst_today,
    resolve_chapter_numbers,
)
from ..sources import AdapterContext, ReleaseInfo, get_adapter
from ..sources.base import CheckResult, SourceMetadata
from .tracker import get_series

logger = logging.getLogger(__name__)

_ACCESS_RANK = {"expired": 0, "unknown": 1, "locked": 2, "free": 3}


def _release_key(release: ReleaseInfo) -> tuple[Any, ...]:
    if release.number is not None:
        return (release.kind, round(float(release.number), 6))
    return (release.kind, clean_space(release.label).casefold())


def merge_check_results(results: list[CheckResult]) -> CheckResult:
    """Объединяет ответы нескольких источников в один список глав.

    Приоритет у бесплатной ссылки, при равенстве — у более раннего источника
    (основного). Дата выхода берётся самая ранняя из известных, чтобы
    перенесённые на другую площадку главы не «омолаживались».
    """
    if not results:
        return CheckResult()
    merged: dict[tuple[Any, ...], ReleaseInfo] = {}
    order: list[tuple[Any, ...]] = []
    for release in (release for result in results for release in result.releases):
        key = _release_key(release)
        existing = merged.get(key)
        if existing is None:
            merged[key] = release
            order.append(key)
            continue
        published = existing.published_at
        if release.published_at and (published is None or release.published_at < published):
            published = release.published_at
        if _ACCESS_RANK.get(release.access_status, 0) > _ACCESS_RANK.get(existing.access_status, 0):
            fallback = existing.url if existing.url and existing.url != release.url else existing.fallback_url
            winner = ReleaseInfo(
                external_id=release.external_id,
                number=release.number,
                label=release.label,
                title=release.title,
                url=release.url,
                published_at=published,
                access_status=release.access_status,
                kind=release.kind,
                fallback_url=fallback,
            )
            merged[key] = winner
        else:
            fallback = existing.fallback_url
            if release.url and release.url != existing.url and not fallback:
                fallback = release.url
            if published != existing.published_at or fallback != existing.fallback_url:
                merged[key] = ReleaseInfo(
                    external_id=existing.external_id,
                    number=existing.number,
                    label=existing.label,
                    title=existing.title,
                    url=existing.url,
                    published_at=published,
                    access_status=existing.access_status,
                    kind=existing.kind,
                    fallback_url=fallback,
                )

    metadata = SourceMetadata()
    for result in results:
        meta = result.metadata
        if not metadata.title_original and meta.title_original:
            metadata.title_original = meta.title_original
        if not metadata.cover_url and meta.cover_url:
            metadata.cover_url = meta.cover_url
        if not metadata.description and meta.description:
            metadata.description = meta.description
        if not metadata.update_schedule and meta.update_schedule:
            metadata.update_schedule = meta.update_schedule
        if metadata.next_release_date is None:
            metadata.next_release_date = meta.next_release_date
            metadata.next_release_announcement = meta.next_release_announcement
        elif meta.next_release_date is not None and meta.next_release_date < metadata.next_release_date:
            metadata.next_release_date = meta.next_release_date
            metadata.next_release_announcement = meta.next_release_announcement

    return CheckResult(releases=[merged[key] for key in order], metadata=metadata)


def _find_chapter_by_number(series: Series, release: ReleaseInfo) -> Chapter | None:
    if release.number is None:
        return None
    for candidate in series.chapters:
        if (
            candidate.kind == release.kind
            and candidate.number is not None
            and abs(candidate.number - release.number) < 1e-6
        ):
            return candidate
    return None


def _find_chapter_by_external(series: Series, external_id: str | None) -> Chapter | None:
    if not external_id:
        return None
    for candidate in series.chapters:
        if candidate.external_id == external_id:
            return candidate
    return None


def _chapter_score(session: Session, chapter: Chapter) -> tuple[int, int]:
    score = 0
    if chapter.published:
        score += 400
    if chapter.translated:
        score += 200
    if chapter.downloaded:
        score += 100
    if chapter.raw_status in ("ready", "queued", "downloading"):
        score += 500
    if chapter.raw_path:
        score += 50
    if chapter.id is not None and session.scalar(
        select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
    ) is not None:
        score += 1000
    if chapter.uid and session.scalar(
        select(StageState).where(StageState.chapter_uid == chapter.uid)
    ) is not None:
        score += 1000
    return score, -(chapter.id or 0)


def _pick_keeper(session: Session, first: Chapter, second: Chapter) -> tuple[Chapter, Chapter]:
    return (first, second) if _chapter_score(session, first) >= _chapter_score(session, second) else (second, first)


def _merge_duplicate_chapter(
    session: Session, series: Series, keeper: Chapter, duplicate: Chapter
) -> None:
    """Схлопывает дубль главы в основную запись, сохраняя прогресс и ссылки."""
    for flag, date_field in (
        ("released", "released_at"),
        ("downloaded", "downloaded_at"),
        ("translated", "translated_at"),
        ("published", "published_at"),
    ):
        if getattr(duplicate, flag) and not getattr(keeper, flag):
            setattr(keeper, flag, True)
            setattr(keeper, date_field, getattr(duplicate, date_field) or getattr(keeper, date_field, None))
    if duplicate.published_note and not keeper.published_note:
        keeper.published_note = duplicate.published_note
    duplicate_has_raw = duplicate.raw_status in ("ready", "queued", "downloading") or bool(duplicate.raw_path)
    keeper_has_raw = keeper.raw_status in ("ready", "queued", "downloading") or bool(keeper.raw_path)
    if duplicate_has_raw and not keeper_has_raw:
        keeper.raw_status = duplicate.raw_status
        keeper.raw_path = duplicate.raw_path
        keeper.raw_pages = duplicate.raw_pages
        keeper.raw_downloaded_at = duplicate.raw_downloaded_at
        keeper.raw_source = duplicate.raw_source
        keeper.raw_error = duplicate.raw_error

    if duplicate.id is not None and keeper.id is not None and keeper.uid and duplicate.uid:
        dup_link = session.scalar(
            select(ChapterLink).where(ChapterLink.tracker_chapter_id == duplicate.id)
        )
        if dup_link is not None:
            keep_link = session.scalar(
                select(ChapterLink).where(ChapterLink.tracker_chapter_id == keeper.id)
            )
            if keep_link is None:
                dup_link.chapter_uid = keeper.uid
                dup_link.tracker_chapter_id = keeper.id
            else:
                session.delete(dup_link)
        if duplicate.uid != keeper.uid:
            for stage in list(
                session.scalars(select(StageState).where(StageState.chapter_uid == duplicate.uid)).all()
            ):
                existing = session.get(StageState, (keeper.uid, stage.stage))
                if existing is None:
                    stage.chapter_uid = keeper.uid
                else:
                    session.delete(stage)

    if duplicate in series.chapters:
        series.chapters.remove(duplicate)
    else:
        session.delete(duplicate)
    session.flush()


def _reconcile_chapter_numbers(session: Session, series: Series) -> None:
    """Чинит номера глав, которые старый парсер подписей посчитал неверно.

    Например, ``55.0`` с подписью «【第55話(1)】» должен быть ``55.01``, а
    ``123.02`` с подписью «【第123話】ベルクローゼとモニカ②» — обычной главой
    ``123`` (кружок относится к названию арки, а не к номеру главы).
    """
    candidates = [
        chapter
        for chapter in list(series.chapters)
        if chapter.kind == "regular" and chapter.number is not None and chapter.label
    ]
    if not candidates:
        return
    parsed_numbers = resolve_chapter_numbers([chapter.label for chapter in candidates])
    for chapter, parsed in zip(candidates, parsed_numbers):
        if chapter not in series.chapters:
            continue
        if parsed is None or abs(parsed - chapter.number) < 1e-6:
            continue
        parsed_is_part = abs(parsed - round(parsed)) > 1e-6
        legacy_integer_base = (
            parsed_is_part and abs(chapter.number - float(int(parsed))) < 1e-6
        )
        delta_hundredths = round((chapter.number - parsed) * 100)
        legacy_added_part = (
            not parsed_is_part
            and 1 <= delta_hundredths <= 20
            and abs((chapter.number - parsed) - delta_hundredths / 100.0) < 1e-6
        )
        if not legacy_integer_base and not legacy_added_part:
            continue
        target = next(
            (
                candidate
                for candidate in series.chapters
                if candidate.id != chapter.id
                and candidate.kind == "regular"
                and candidate.number is not None
                and abs(candidate.number - parsed) < 1e-6
            ),
            None,
        )
        if target is None:
            chapter.number = parsed
        else:
            keeper, duplicate = _pick_keeper(session, target, chapter)
            if keeper is chapter:
                _merge_duplicate_chapter(session, series, keeper, duplicate)
                keeper.number = parsed
            else:
                _merge_duplicate_chapter(session, series, keeper, duplicate)
    session.flush()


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
    by_external = _find_chapter_by_external(series, release.external_id)
    by_number = _find_chapter_by_number(series, release)

    chapter: Chapter | None = None
    if by_number is not None and by_external is not None and by_number is not by_external:
        keeper, duplicate = _pick_keeper(session, by_number, by_external)
        _merge_duplicate_chapter(session, series, keeper, duplicate)
        chapter = keeper
    elif by_number is not None:
        chapter = by_number
    elif by_external is not None:
        chapter = by_external

    if chapter is None and release.number is None and release.label:
        label_key = clean_space(release.label).casefold()
        chapter = next(
            (
                candidate
                for candidate in series.chapters
                if candidate.kind == release.kind
                and candidate.number is None
                and clean_space(candidate.label).casefold() == label_key
            ),
            None,
        )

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
            fallback_url=release.fallback_url,
            released=True,
            released_at=release.published_at or today,
            first_seen_at=now,
            access_status=release.access_status,
            raw_status="none",
        )
        session.add(chapter)
        series.chapters.append(chapter)
        return True, release.access_status == "free", chapter

    was_manual_label = chapter.external_id in (None, "")
    was_free = chapter.access_status == "free"
    if not was_manual_label:
        chapter.label = release.label
        chapter.title = release.title
    if release.external_id:
        chapter.external_id = release.external_id
    chapter.official_url = release.url or chapter.official_url
    chapter.fallback_url = release.fallback_url
    chapter.released = True
    if release.published_at and (
        chapter.released_at is None or release.published_at < chapter.released_at
    ):
        chapter.released_at = release.published_at
    elif chapter.released_at is None:
        chapter.released_at = today
    chapter.access_status = release.access_status
    chapter.kind = release.kind
    if release.number is None:
        # Убираем временный отрицательный номер после двухфазного перенумерования.
        if chapter.number is not None:
            chapter.number = None
    elif chapter.number is None or abs(chapter.number - release.number) > 1e-6:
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
        else:
            keeper, duplicate = _pick_keeper(session, chapter, conflict)
            _merge_duplicate_chapter(session, series, keeper, duplicate)
            chapter = keeper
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
    _reconcile_chapter_numbers(session, series)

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
    sources: list[tuple[str, str]] = [(series.platform, series.source_url)]
    if series.alternate_source_url:
        alternate_platform = series.alternate_platform or detect_platform(series.alternate_source_url)
        sources.append((alternate_platform, series.alternate_source_url))
    if progress:
        progress(
            "Проверяем официальные источники…" if len(sources) > 1 else "Проверяем официальный источник…"
        )
    started = time.perf_counter()
    try:
        results: list[CheckResult] = []
        first_error: Exception | None = None
        for index, (platform, source_url) in enumerate(sources):
            try:
                adapter = get_adapter(platform)
                results.append(adapter.check(source_url, context))
            except Exception as exc:  # noqa: BLE001
                if first_error is None:
                    first_error = exc
                logger.warning(
                    "Не удалось проверить %s-источник тайтла %s (%s): %s",
                    "основной" if index == 0 else "дополнительный",
                    series_id,
                    source_url,
                    exc,
                )
        if not results:
            raise first_error or RuntimeError("Не удалось проверить источники тайтла")
        result = merge_check_results(results) if len(results) > 1 else results[0]
        elapsed = int((time.perf_counter() - started) * 1000)
        _, _, run = apply_check_result(session, series, result)
        run.duration_ms = elapsed
        candidate_ids = list(getattr(series, "_auto_download_candidates", []) or [])
        if candidate_ids or series.auto_download_queue:
            from .jobs import enqueue_auto_downloads

            try:
                # В работу ставится только одна глава; остальные ждут в
                # очереди серии и запускаются по мере завершения предыдущей.
                enqueue_auto_downloads(session, int(series.id), [int(cid) for cid in candidate_ids])
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Не удалось поставить автоскачивание тайтла %s: %s",
                    series_id,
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
