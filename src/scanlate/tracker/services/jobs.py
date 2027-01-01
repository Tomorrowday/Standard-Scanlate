from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta
from typing import Any

from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from ..config import Config
from ..db import Database, run_with_db_retry
from ..downloaders import get_downloader
from ..downloaders.base import DownloadError
from ..errors import AppError, ConflictError, JobCancelled, NotFoundError
from ..models import Chapter, Job, Series, utcnow
from ..parsing import detect_platform, jst_today
from ..sources import AdapterContext
from ..sources.base import SourceError as SourceErrorClass
from .downloads import execute_download
from .monitoring import check_series_now
from .tracker import get_chapter, get_series

logger = logging.getLogger(__name__)

CHECK_PLATFORMS = {
    "yanmaga",
    "comicdays",
    "comicwalker",
    "nicovideo",
    "pocket",
    "webry",
    "kuragebunch",
    "championcross",
    "6b",
    "jumpplus",
    "tonarinoyj",
}
ACTIVE_JOB_STATUSES = ("queued", "running", "cancelling")

# События отмены выполняющихся задач (живут только в памяти процесса).
_cancel_lock = threading.Lock()
_cancel_events: dict[int, threading.Event] = {}


def _register_cancel_event(job_id: int) -> threading.Event:
    event = threading.Event()
    with _cancel_lock:
        _cancel_events[job_id] = event
    return event


def _unregister_cancel_event(job_id: int) -> None:
    with _cancel_lock:
        _cancel_events.pop(job_id, None)


def _request_cancel_event(job_id: int) -> None:
    with _cancel_lock:
        event = _cancel_events.get(job_id)
    if event is not None:
        event.set()


def _raise_if_cancelled(job_id: int) -> None:
    with _cancel_lock:
        event = _cancel_events.get(job_id)
    if event is not None and event.is_set():
        raise JobCancelled()


def _active_job(
    session: Session,
    job_type: str,
    *,
    series_id: int | None = None,
    chapter_id: int | None = None,
) -> Job | None:
    query = select(Job).where(Job.type == job_type, Job.status.in_(ACTIVE_JOB_STATUSES))
    if series_id is not None:
        query = query.where(Job.series_id == series_id)
    if chapter_id is not None:
        query = query.where(Job.chapter_id == chapter_id)
    return session.scalar(query.order_by(Job.id).limit(1))


def enqueue_check(session: Session, series_id: int) -> Job:
    series = get_series(session, series_id)
    if series.platform not in CHECK_PLATFORMS and (
        not series.alternate_source_url or series.alternate_platform not in CHECK_PLATFORMS
    ):
        raise AppError("Для этой площадки мониторинг пока не поддерживается")
    existing = _active_job(session, "check_series", series_id=series_id)
    if existing is not None:
        return existing
    job = Job(type="check_series", status="queued", series_id=series_id, message="В очереди")
    session.add(job)
    session.flush()
    return job


def enqueue_check_all(session: Session) -> tuple[list[Job], int]:
    series_list = list(
        session.scalars(
            select(Series).where(Series.is_tracked.is_(True), Series.platform.in_(CHECK_PLATFORMS)).order_by(Series.id)
        ).all()
    )
    jobs: list[Job] = []
    created = 0
    for series in series_list:
        existing = _active_job(session, "check_series", series_id=series.id)
        if existing is not None:
            jobs.append(existing)
            continue
        job = enqueue_check(session, series.id)
        jobs.append(job)
        created += 1
    return jobs, created


def enqueue_download(
    session: Session,
    chapter_id: int,
    *,
    overwrite: bool = False,
    auto: bool = False,
) -> Job:
    chapter = get_chapter(session, chapter_id)
    series = get_series(session, chapter.series_id)
    chapter_platform = series.platform
    if chapter.official_url:
        detected_platform = detect_platform(chapter.official_url)
        if detected_platform != "other":
            chapter_platform = detected_platform
    try:
        get_downloader(chapter_platform)
    except DownloadError as exc:
        raise AppError(str(exc)) from exc
    if chapter.raw_status == "ready" and not overwrite:
        raise ConflictError("Raw этой главы уже скачан или привязан")
    if chapter.raw_status in ("queued", "downloading"):
        existing = _active_job(session, "download_chapter", chapter_id=chapter_id)
        if existing is not None:
            return existing
        raise ConflictError("Скачивание этой главы уже выполняется")
    existing = _active_job(session, "download_chapter", chapter_id=chapter_id)
    if existing is not None:
        return existing
    payload: dict[str, Any] = {}
    if overwrite:
        payload["overwrite"] = True
    if auto:
        payload["auto"] = True
    job = Job(
        type="download_chapter",
        status="queued",
        series_id=series.id,
        chapter_id=chapter.id,
        message="В очереди",
        payload=json.dumps(payload) if payload else None,
    )
    session.add(job)
    chapter.raw_status = "queued"
    chapter.raw_error = None
    session.flush()
    return job


def _auto_queue_ids(series: Series) -> list[int]:
    if not series.auto_download_queue:
        return []
    try:
        raw = json.loads(series.auto_download_queue)
    except (TypeError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    result: list[int] = []
    for value in raw:
        try:
            chapter_id = int(value)
        except (TypeError, ValueError):
            continue
        if chapter_id not in result:
            result.append(chapter_id)
    return result


def _save_auto_queue(series: Series, chapter_ids: list[int]) -> None:
    series.auto_download_queue = json.dumps(chapter_ids) if chapter_ids else None


def _active_series_download(session: Session, series_id: int) -> Job | None:
    return session.scalar(
        select(Job)
        .where(
            Job.type == "download_chapter",
            Job.series_id == series_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
        .order_by(Job.id)
        .limit(1)
    )


def enqueue_auto_downloads(session: Session, series_id: int, chapter_ids: list[int]) -> Job | None:
    """Добавляет главы в очередь автоскачивания и ставит в работу только одну."""
    series = get_series(session, series_id)
    queue = _auto_queue_ids(series)
    for chapter_id in chapter_ids:
        cid = int(chapter_id)
        if cid not in queue:
            queue.append(cid)
    _save_auto_queue(series, queue)
    session.flush()
    return promote_next_auto_download(session, series)


def promote_next_auto_download(session: Session, series: Series) -> Job | None:
    """Берёт следующую главу автоскачивания, если у серии нет активной загрузки."""
    active = _active_series_download(session, int(series.id))
    if active is not None:
        return active
    queue = _auto_queue_ids(series)
    while queue:
        chapter_id = queue.pop(0)
        chapter = session.get(Chapter, chapter_id)
        if chapter is None or chapter.series_id != series.id:
            continue
        if chapter.downloaded or chapter.raw_status in ("ready", "queued", "downloading"):
            continue
        try:
            job = enqueue_download(session, chapter_id, auto=True)
        except Exception as exc:  # noqa: BLE001 - пробуем следующую главу очереди
            logger.warning("Не удалось поставить автоскачивание главы %s: %s", chapter_id, exc)
            continue
        _save_auto_queue(series, queue)
        session.flush()
        return job
    _save_auto_queue(series, [])
    session.flush()
    return None


def _reset_chapter_after_cancel(session: Session, chapter_id: int | None) -> None:
    if chapter_id is None:
        return
    chapter = session.get(Chapter, chapter_id)
    if chapter is None or chapter.raw_status == "ready":
        return
    if chapter.raw_status in ("queued", "downloading", "failed"):
        chapter.raw_status = "ready" if chapter.raw_path else "none"
        chapter.raw_error = None


def _clear_series_auto_queue(session: Session, series_id: int | None) -> None:
    if series_id is None:
        return
    series = session.get(Series, series_id)
    if series is not None and series.auto_download_queue:
        series.auto_download_queue = None


def cancel_job(session: Session, job_id: int) -> Job:
    """Отменяет задачу: из очереди — сразу, выполняющуюся — по флагу отмены."""
    job = session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Задача не найдена")
    if job.status == "queued":
        job.status = "cancelled"
        job.message = "Отменено"
        job.error = None
        job.finished_at = utcnow()
        _reset_chapter_after_cancel(session, job.chapter_id)
        if job.type == "download_chapter" and parse_job_payload(job).get("auto"):
            _clear_series_auto_queue(session, job.series_id)
    elif job.status in ("running", "cancelling"):
        job.status = "cancelling"
        job.message = "Отмена…"
        _request_cancel_event(job_id)
    else:
        raise ConflictError("Отменить можно только задачу в очереди или в работе")
    session.flush()
    return job


def cancel_all_jobs(session: Session) -> list[Job]:
    """Отменяет все активные задачи и очищает очереди автоскачивания."""
    jobs = list(
        session.scalars(
            select(Job)
            .where(Job.status.in_(ACTIVE_JOB_STATUSES))
            .order_by(Job.id)
        ).all()
    )
    for job in jobs:
        if job.status == "queued":
            job.status = "cancelled"
            job.message = "Отменено"
            job.error = None
            job.finished_at = utcnow()
            _reset_chapter_after_cancel(session, job.chapter_id)
        else:
            job.status = "cancelling"
            job.message = "Отмена…"
            _request_cancel_event(int(job.id))
    for series in session.scalars(select(Series).where(Series.auto_download_queue.is_not(None))).all():
        series.auto_download_queue = None
    session.flush()
    return jobs


def retry_job(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Задача не найдена")
    if job.status not in ("failed", "cancelled"):
        raise ConflictError("Перезапустить можно только задачу с ошибкой или отменённую")

    if job.type == "check_series":
        if job.series_id is None:
            raise ConflictError("Тайтл задачи был удалён")
        active = _active_job(session, "check_series", series_id=job.series_id)
        if active is not None and active.id != job.id:
            raise ConflictError("Проверка этого тайтла уже стоит в очереди")
    elif job.type == "download_chapter":
        if job.chapter_id is None:
            raise ConflictError("Глава задачи была удалена")
        chapter = get_chapter(session, job.chapter_id)
        can_overwrite = bool(parse_job_payload(job).get("overwrite"))
        if chapter.raw_status == "ready" and not can_overwrite:
            raise ConflictError("Raw этой главы уже готов")
        active = _active_job(session, "download_chapter", chapter_id=chapter.id)
        if active is not None and active.id != job.id:
            raise ConflictError("Скачивание этой главы уже стоит в очереди")
        chapter.raw_status = "queued"
        chapter.raw_error = None
    else:
        raise AppError("Неизвестный тип задачи")

    job.status = "queued"
    job.progress = 0
    job.message = "В очереди"
    job.error = None
    job.started_at = None
    job.finished_at = None
    session.flush()
    return job


def delete_failed_job(session: Session, job_id: int) -> None:
    """Удаляет сообщение о завершившейся с ошибкой задаче (саму задачу)."""
    job = session.get(Job, job_id)
    if job is None:
        raise NotFoundError("Задача не найдена")
    if job.status != "failed":
        raise ConflictError("Удалить можно только задачу с ошибкой")
    session.delete(job)
    session.flush()


RELEASE_POLL_WINDOW = timedelta(days=3)


def _release_target_date(series: Series):
    """Дата ожидаемой главы для пуллинга: ручная или анонсированная, но не прогноз."""
    if series.status == "completed":
        return None
    return series.next_release_date or series.next_release_announced_date


def list_due_series(
    session: Session,
    config: Config,
    settings: dict[str, Any],
    *,
    startup_at: Any | None = None,
) -> list[int]:
    now = utcnow()
    today = jst_today(now)
    default_interval = int(settings.get("check_interval_minutes", 60))
    scan_mode = str(settings.get("scan_mode") or "interval")
    if scan_mode not in ("on_start", "daily", "weekly", "interval"):
        scan_mode = "interval"
    poll_interval = int(settings.get("release_poll_interval_minutes", 30) or 30)
    if scan_mode == "daily":
        interval_minutes = 24 * 60
    elif scan_mode == "weekly":
        interval_minutes = 7 * 24 * 60
    elif scan_mode == "interval":
        interval_minutes = default_interval
    else:
        interval_minutes = default_interval
    due: list[int] = []
    series_list = session.scalars(
        select(Series).where(Series.is_tracked.is_(True), Series.platform.in_(CHECK_PLATFORMS)).order_by(Series.id)
    ).all()
    for series in series_list:
        if _active_job(session, "check_series", series_id=series.id) is not None:
            continue

        # Публикация ожидаемой главы: пуллим с отдельным интервалом, пока глава не выйдет.
        target = _release_target_date(series)
        if target is not None and target <= today:
            if series.release_poll_date != target or series.release_poll_started_at is None:
                series.release_poll_date = target
                series.release_poll_started_at = now
            elif now - series.release_poll_started_at > RELEASE_POLL_WINDOW:
                series.release_poll_date = None
                series.release_poll_started_at = None
                target = None
            if target is not None:
                if series.last_checked_at is None or now - series.last_checked_at >= timedelta(
                    minutes=poll_interval
                ):
                    due.append(series.id)
                continue
        elif series.release_poll_date is not None:
            series.release_poll_date = None
            series.release_poll_started_at = None

        # Индивидуальный интервал тайтла имеет приоритет над глобальным режимом.
        if series.check_interval_minutes:
            if series.last_checked_at is None or now - series.last_checked_at >= timedelta(
                minutes=int(series.check_interval_minutes)
            ):
                due.append(series.id)
            continue

        if scan_mode == "on_start":
            if startup_at is None:
                if series.last_checked_at is None:
                    due.append(series.id)
            elif series.last_checked_at is None or series.last_checked_at < startup_at:
                due.append(series.id)
            continue

        if scan_mode in ("daily", "weekly"):
            if series.last_checked_at is None or now - series.last_checked_at >= timedelta(
                minutes=interval_minutes
            ):
                due.append(series.id)
            continue

        if series.last_checked_at is None or now - series.last_checked_at >= timedelta(minutes=interval_minutes):
            due.append(series.id)
    return due


# --------------------------------------------------------------------------- #
# Выполнение задач (фоновый воркер)
# --------------------------------------------------------------------------- ##

def recover_interrupted_jobs(db: Database) -> int:
    """После перезапуска помечаем прерванные задачи ошибкой, чтобы их можно было перезапустить."""
    recovered = 0
    with db.session() as session:
        interrupted = list(
            session.scalars(select(Job).where(Job.status.in_(("running", "cancelling")))).all()
        )
        for job in interrupted:
            recovered += 1
            if job.status == "cancelling":
                job.status = "cancelled"
                job.message = "Отменено"
                job.error = None
                job.finished_at = utcnow()
                _reset_chapter_after_cancel(session, job.chapter_id)
                continue
            job.status = "failed"
            job.error = "Выполнение прервано перезапуском приложения"
            job.message = "Прервано"
            job.finished_at = utcnow()
            if job.type == "download_chapter" and job.chapter_id is not None:
                chapter = session.get(Chapter, job.chapter_id)
                if chapter is not None and chapter.raw_status != "ready":
                    chapter.raw_status = "failed"
                    chapter.raw_error = "Скачивание прервано перезапуском приложения"
    return recovered


def claim_next_job(db: Database) -> int | None:
    with db.session() as session:
        # Явные задачи пользователя (скачивание) важнее фоновых проверок источников:
        # длинная очередь автопроверок не должна надолго блокировать скачивания.
        priority = case((Job.type == "download_chapter", 0), else_=1)
        job = session.scalar(
            select(Job)
            .where(Job.status == "queued")
            .order_by(priority, Job.created_at, Job.id)
            .limit(1)
        )
        if job is None:
            return None
        job.status = "running"
        job.started_at = utcnow()
        job.finished_at = None
        job.attempts = (job.attempts or 0) + 1
        job.progress = 0
        job.message = "Выполняется…"
        job.error = None
        if job.type == "download_chapter" and job.chapter_id is not None:
            chapter = session.get(Chapter, job.chapter_id)
            if chapter is not None:
                chapter.raw_status = "downloading"
                chapter.raw_error = None
        return job.id


def _update_job(db: Database, job_id: int, **fields: Any) -> None:
    """Обновляет поля задачи. Ошибка записи прогресса не должна ронять саму задачу."""
    if not fields:
        return
    if "progress" in fields and fields["progress"] is not None:
        fields["progress"] = max(0.0, min(100.0, float(fields["progress"])))
    if "message" in fields and fields["message"] is not None:
        fields["message"] = str(fields["message"])[:2000]

    def apply() -> None:
        with db.session() as session:
            connection = None
            if db.url.startswith("sqlite"):
                # Прогресс — второстепенные данные: не ждём долго чужую
                # длинную транзакцию, чтобы не тормозить скачивание.
                connection = session.connection()
                connection.exec_driver_sql("PRAGMA busy_timeout=750")
            try:
                session.execute(
                    update(Job).where(Job.id == job_id).values(**fields)
                )
            finally:
                if connection is not None:
                    # Возвращаем таймаут соединения в пул в исходное состояние.
                    connection.exec_driver_sql("PRAGMA busy_timeout=15000")

    try:
        apply()
    except Exception as exc:  # noqa: BLE001 - прогресс не должен прерывать задачу
        logger.warning("Не удалось обновить прогресс задачи %s: %s", job_id, exc)


def _finish_job(
    db: Database,
    job_id: int,
    status: str,
    *,
    progress: float | None = None,
    message: str | None = None,
    error: str | None = None,
) -> None:
    def apply() -> None:
        with db.session() as session:
            job = session.get(Job, job_id)
            if job is None:
                return
            if job.status == "cancelled" and status != "cancelled":
                return
            job.status = status
            job.finished_at = utcnow()
            if progress is not None:
                job.progress = max(0.0, min(100.0, float(progress)))
            if message is not None:
                job.message = message[:2000]
            if error is not None:
                job.error = error[:4000]
            elif status == "succeeded":
                job.error = None

    run_with_db_retry(apply)


def _job_error_text(exc: Exception) -> str:
    if isinstance(exc, AppError):
        text = exc.detail
    elif isinstance(exc, (SourceErrorClass, DownloadError)):
        text = str(exc)
    else:
        text = str(exc)
    text = text.strip() or type(exc).__name__
    return text[:4000]


def execute_job(db: Database, context: AdapterContext, job_id: int) -> None:
    """Выполняет одну задачу. Все ошибки сохраняются в задаче и не выбрасываются дальше."""
    with db.session() as session:
        job = session.get(Job, job_id)
        if job is None or job.status == "cancelled":
            return
        job_type = job.type
        series_id = job.series_id
        chapter_id = job.chapter_id
        already_cancelling = job.status == "cancelling"

    cancel_event = _register_cancel_event(job_id)
    if already_cancelling:
        cancel_event.set()

    try:
        _raise_if_cancelled(job_id)
        if job_type == "check_series":
            if series_id is None:
                raise AppError("Тайтл задачи был удалён")

            def report(message: str) -> None:
                _raise_if_cancelled(job_id)
                try:
                    _update_job(db, job_id, message=message)
                except Exception as exc:  # noqa: BLE001 - прогресс не должен ронять проверку
                    logger.warning("Не удалось обновить прогресс проверки %s: %s", job_id, exc)

            with db.session() as session:
                run = check_series_now(session, series_id, context, progress=report)
            _raise_if_cancelled(job_id)
            _finish_job(
                db,
                job_id,
                "succeeded",
                progress=100,
                message=run.message or "Проверка завершена",
            )
        elif job_type == "download_chapter":
            if chapter_id is None:
                raise AppError("Глава задачи была удалена")

            def report(percent: float, message: str) -> None:
                _raise_if_cancelled(job_id)
                try:
                    _update_job(db, job_id, progress=percent, message=message)
                except Exception as exc:  # noqa: BLE001 - прогресс не должен ронять скачивание
                    logger.warning("Не удалось обновить прогресс скачивания %s: %s", job_id, exc)

            message = execute_download(db, context, job_id, report)
            _raise_if_cancelled(job_id)
            _finish_job(db, job_id, "succeeded", progress=100, message=message)
        else:
            raise AppError(f"Неизвестный тип задачи: {job_type}")
    except JobCancelled:
        logger.info("Задача %s (%s) отменена пользователем", job_id, job_type)
        try:
            _finish_job(db, job_id, "cancelled", message="Отменено", error=None)
        except Exception as exc:  # noqa: BLE001 - не маскируем отмену ошибкой БД
            logger.warning("Не удалось сохранить отмену задачи %s: %s", job_id, exc)
        try:
            run_with_db_retry(lambda: _reset_chapter_after_cancel_in_db(db, chapter_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось сбросить статус главы %s: %s", chapter_id, exc)
    except Exception as exc:  # noqa: BLE001 - задача должна завершиться со статусом failed
        text = _job_error_text(exc)
        logger.warning("Задача %s (%s) завершилась ошибкой: %s", job_id, job_type, text)
        try:
            _finish_job(db, job_id, "failed", message="Ошибка", error=text)
        except Exception as finish_exc:  # noqa: BLE001
            logger.warning("Не удалось сохранить ошибку задачи %s: %s", job_id, finish_exc)
        if job_type == "download_chapter" and chapter_id is not None:
            def mark_failed() -> None:
                with db.session() as session:
                    chapter = session.get(Chapter, chapter_id)
                    if chapter is not None and chapter.raw_status != "ready":
                        chapter.raw_status = "failed"
                        chapter.raw_error = text[:2000]

            try:
                run_with_db_retry(mark_failed)
            except Exception as mark_exc:  # noqa: BLE001
                logger.warning("Не удалось отметить главу %s ошибочной: %s", chapter_id, mark_exc)
    finally:
        _unregister_cancel_event(job_id)


def _reset_chapter_after_cancel_in_db(db: Database, chapter_id: int | None) -> None:
    if chapter_id is None:
        return
    with db.session() as session:
        _reset_chapter_after_cancel(session, chapter_id)


def parse_job_payload(job: Job) -> dict[str, Any]:
    if not job.payload:
        return {}
    try:
        return json.loads(job.payload)
    except ValueError:
        return {}
