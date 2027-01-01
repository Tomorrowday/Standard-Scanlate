from __future__ import annotations

import json
from pathlib import Path
from threading import Lock

import pytest
from sqlalchemy import select

from scanlate.tracker.downloaders.base import DownloadOutcome
from scanlate.tracker.errors import LockedContentError
from scanlate.tracker.models import Chapter, Job, Series
from scanlate.tracker.schemas import ChapterCreate, SeriesCreate
from scanlate.tracker.services.jobs import (
    claim_next_job,
    enqueue_download,
    execute_job,
    recover_interrupted_jobs,
    retry_job,
)
from scanlate.tracker.services.tracker import create_chapter, create_series
from scanlate.tracker.sources import AdapterContext
from scanlate.tracker.settings import get_settings

pytestmark = pytest.mark.unit


class FakeDownloader:
    fail = False

    def download(self, request, target_dir, progress):
        progress(10, "Начинаем")
        if FakeDownloader.fail:
            raise LockedContentError("Глава закрыта")
        (target_dir / "001.jpg").write_bytes(b"\xff\xd8\xff\xe0first-page")
        (target_dir / "002.jpg").write_bytes(b"\xff\xd8\xff\xe0second-page")
        progress(80, "Скачано страниц: 2/2")
        return DownloadOutcome(pages=2, adapter="fake")


def make_context(db, config):
    with db.session() as session:
        settings = get_settings(session, config)
    return AdapterContext(config=config, settings=settings, browser_lock=Lock())


def make_series_chapter(db):
    with db.session() as session:
        series = create_series(
            session,
            SeriesCreate(
                title_original="Тайтл",
                title_ru="Тайтл",
                source_url="https://sp.manga.nicovideo.jp/comic/10001",
                platform="nicovideo",
            ),
        )
        chapter = create_chapter(session, series.id, ChapterCreate(number=1))
        session.flush()
        return series.id, chapter.id


def test_download_job_success_and_retry(db, config, monkeypatch):
    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    sid, cid = make_series_chapter(db)

    with db.session() as session:
        job = enqueue_download(session, cid)
        job_id = job.id
        assert job.status == "queued"
    with db.session() as session:
        chapter = session.get(Chapter, cid)
        assert chapter.raw_status == "queued"

    claimed = claim_next_job(db)
    assert claimed == job_id
    execute_job(db, context, job_id)

    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "succeeded"
        assert job.progress == 100
        assert "Скачано страниц: 2" in (job.message or "")
        assert chapter.raw_status == "ready"
        assert chapter.raw_pages == 2
        assert chapter.raw_source == "downloader"
        raw_path = chapter.raw_path

    from pathlib import Path
    from scanlate.tracker.library import resolve_library_root

    target = Path(raw_path)
    assert target.is_relative_to(config.library_root)
    assert target.name == "raw"
    assert (target / "001.jpg").is_file()
    assert not (target / "manifest.json").exists()
    manifest = json.loads(
        (config.data_dir / "raw_manifests" / str(cid) / "manifest.json").read_text(encoding="utf-8")
    )
    assert manifest["page_count"] == 2
    assert [p["file"] for p in manifest["pages"]] == ["001.jpg", "002.jpg"]
    assert manifest["adapter"] == "fake"
    assert manifest["chapter"]["id"] == cid
    assert not (config.library_root / ".tmp" / f"job-{job_id}").exists()
    assert not (config.data_dir / "raw").exists()

    # Готовый raw повторно не скачивается.
    with db.session() as session:
        from scanlate.tracker.errors import ConflictError

        try:
            enqueue_download(session, cid)
            raise AssertionError("ожидался ConflictError")
        except ConflictError:
            pass


def test_download_followup_connects_chapter_to_translation(db, config, monkeypatch):
    from scanlate.tracker.worker import BackgroundWorker
    from scanlate.translator.models import Page as TranslatorPage
    from scanlate.translator.models import TranslatorChapter

    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    _sid, cid = make_series_chapter(db)

    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    claim_next_job(db)
    execute_job(db, context, job_id)

    worker = BackgroundWorker(db, config)
    worker._handle_download_followup(job_id)

    with db.session() as session:
        tch = session.scalar(
            select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == cid)
        )
        assert tch is not None
        pages = list(
            session.scalars(
                select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
            ).all()
        )
        assert [Path(p.file_path).name for p in pages] == ["001.jpg", "002.jpg"]


def test_redownload_replaces_raw_without_duplicate_folder(db, config, monkeypatch):
    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    _sid, cid = make_series_chapter(db)

    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    claim_next_job(db)
    execute_job(db, context, job_id)

    from pathlib import Path

    from scanlate.tracker.library import (
        get_stage_state,
        set_sidecar_operation,
        set_stage_state,
    )

    with db.session() as session:
        chapter = session.get(Chapter, cid)
        raw_dir = Path(chapter.raw_path)
        chapter_dir = raw_dir.parent
        uid = chapter.uid
        (raw_dir / "old-extra.jpg").write_bytes(b"\xff\xd8\xff\xe0old")
        set_sidecar_operation(chapter_dir, "upscale", True, root=config.library_root)
        set_stage_state(session, uid, "upscale", "ready")

    with db.session() as session:
        job_id = enqueue_download(session, cid, overwrite=True).id
        assert json.loads(session.get(Job, job_id).payload)["overwrite"] is True
    assert claim_next_job(db) == job_id
    execute_job(db, context, job_id)

    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "succeeded"
        assert chapter.raw_status == "ready"
        assert Path(chapter.raw_path) == raw_dir
        assert (raw_dir / "001.jpg").is_file()
        assert not (raw_dir / "old-extra.jpg").exists()
        assert sorted(p.name for p in chapter_dir.parent.iterdir()) == ["Глава 001"]
        assert json.loads((chapter_dir / "chapter.json").read_text(encoding="utf-8"))["operations"]["upscale"] is False
        assert get_stage_state(session, chapter.uid, "upscale") is None


def test_failed_redownload_keeps_existing_raw_ready(db, config, monkeypatch):
    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    _sid, cid = make_series_chapter(db)
    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    claim_next_job(db)
    execute_job(db, context, job_id)

    from pathlib import Path

    with db.session() as session:
        chapter = session.get(Chapter, cid)
        raw_dir = Path(chapter.raw_path)

    FakeDownloader.fail = True
    with db.session() as session:
        job_id = enqueue_download(session, cid, overwrite=True).id
    assert claim_next_job(db) == job_id
    execute_job(db, context, job_id)

    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "failed"
        assert chapter.raw_status == "ready"
        assert (raw_dir / "001.jpg").is_file()


def test_download_failure_and_retry(db, config, monkeypatch):
    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = True
    context = make_context(db, config)
    sid, cid = make_series_chapter(db)

    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    claim_next_job(db)
    execute_job(db, context, job_id)

    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "failed"
        assert job.error == "Глава закрыта"
        assert chapter.raw_status == "failed"
        assert chapter.raw_error == "Глава закрыта"
        assert job.attempts == 1

    with db.session() as session:
        retried = retry_job(session, job_id)
        assert retried.status == "queued"
        assert retried.error is None
        chapter = session.get(Chapter, cid)
        assert chapter.raw_status == "queued"
        assert chapter.raw_error is None

    FakeDownloader.fail = False
    assert claim_next_job(db) == job_id
    execute_job(db, context, job_id)
    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "succeeded"
        assert job.attempts == 2
        assert chapter.raw_status == "ready"


def test_recover_interrupted_jobs(db, config, monkeypatch):
    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    sid, cid = make_series_chapter(db)
    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    assert claim_next_job(db) == job_id

    recovered = recover_interrupted_jobs(db)
    assert recovered == 1
    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "failed"
        assert "перезапуском" in (job.error or "")
        assert chapter.raw_status == "failed"
        assert claim_next_job(db) is None


def test_download_job_has_priority_over_check_jobs(db, config):
    from scanlate.tracker.services.jobs import enqueue_check

    sid, cid = make_series_chapter(db)
    with db.session() as session:
        check_job = enqueue_check(session, sid)
        check_id = check_job.id
        download_id = enqueue_download(session, cid).id
    assert claim_next_job(db) == download_id
    assert claim_next_job(db) == check_id


def test_worker_schedules_due_checks_one_at_a_time(db, config):
    from scanlate.tracker.worker import BackgroundWorker

    with db.session() as session:
        for index in range(2):
            create_series(
                session,
                SeriesCreate(
                    title_original=f"Тайтл {index}",
                    source_url=f"https://sp.manga.nicovideo.jp/comic/{10000 + index}",
                    platform="nicovideo",
                ),
            )

    worker = BackgroundWorker(db, config)
    worker._schedule_due()
    with db.session() as session:
        queued = session.scalars(
            select(Job).where(Job.type == "check_series", Job.status == "queued")
        ).all()
        assert len(queued) == 1


def test_cancel_queued_download_job_resets_chapter(db):
    from scanlate.tracker.services.jobs import cancel_job

    _sid, cid = make_series_chapter(db)
    with db.session() as session:
        job = enqueue_download(session, cid)
        job_id = job.id
    with db.session() as session:
        cancelled = cancel_job(session, job_id)
        assert cancelled.status == "cancelled"
        assert cancelled.message == "Отменено"
        chapter = session.get(Chapter, cid)
        assert chapter.raw_status == "none"
    assert claim_next_job(db) is None


def test_cancel_running_job_marks_cancelled_before_execution(db, config, monkeypatch):
    from scanlate.tracker.services.jobs import cancel_job

    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    _sid, cid = make_series_chapter(db)
    with db.session() as session:
        job_id = enqueue_download(session, cid).id
    assert claim_next_job(db) == job_id
    with db.session() as session:
        cancelled = cancel_job(session, job_id)
        assert cancelled.status == "cancelling"
    execute_job(db, context, job_id)
    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "cancelled"
        assert chapter.raw_status == "none"


def test_cancel_all_and_retry_cancelled_job(db, config, monkeypatch):
    from scanlate.tracker.services.jobs import cancel_all_jobs

    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    _sid, cid = make_series_chapter(db)
    with db.session() as session:
        first = enqueue_download(session, cid).id
        second = enqueue_download(
            session,
            create_chapter(session, _sid, ChapterCreate(number=2)).id,
        ).id
        cancelled = cancel_all_jobs(session)
        assert {job.id for job in cancelled} == {first, second}
    with db.session() as session:
        assert session.get(Job, first).status == "cancelled"
        retried = retry_job(session, first)
        assert retried.status == "queued"


def test_download_survives_temporary_database_lock(db, config, monkeypatch):
    import sqlite3
    import time

    from scanlate.tracker.services.jobs import _update_job

    monkeypatch.setattr("scanlate.tracker.services.downloads.get_downloader", lambda platform: FakeDownloader())
    FakeDownloader.fail = False
    context = make_context(db, config)
    _sid, cid = make_series_chapter(db)
    with db.session() as session:
        job_id = enqueue_download(session, cid).id

    # 1. Обновление прогресса при занятой БД не бросает ошибку и не ждёт 15 секунд.
    lock_conn = sqlite3.connect(str(config.data_dir / "test.db"), timeout=1.0)
    try:
        lock_conn.execute("BEGIN IMMEDIATE")
        started = time.monotonic()
        _update_job(db, job_id, progress=5, message="Проверка")
        assert time.monotonic() - started < 3.0
    finally:
        if lock_conn.in_transaction:
            lock_conn.rollback()
        lock_conn.close()

    # 2. Даже если запись прогресса падает, сама задача скачивания завершается успешно.
    def broken_update(*args, **kwargs):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr("scanlate.tracker.services.jobs._update_job", broken_update)
    assert claim_next_job(db) == job_id
    execute_job(db, context, job_id)
    with db.session() as session:
        job = session.get(Job, job_id)
        chapter = session.get(Chapter, cid)
        assert job.status == "succeeded"
        assert job.progress == 100
        assert chapter.raw_status == "ready"


def test_auto_download_queues_one_chapter_at_a_time(db):
    from scanlate.tracker.services.jobs import enqueue_auto_downloads, promote_next_auto_download

    with db.session() as session:
        from scanlate.tracker.services.tracker import create_series
        from scanlate.tracker.schemas import SeriesCreate

        series = create_series(
            session,
            SeriesCreate(
                title_original="Auto",
                source_url="https://yanmaga.jp/comics/auto",
                platform="yanmaga",
                auto_download_new=True,
            ),
        )
        chapter_ids = [
            create_chapter(session, series.id, ChapterCreate(number=number)).id
            for number in (1, 2, 3)
        ]
        job = enqueue_auto_downloads(session, series.id, chapter_ids)
        assert job is not None
        assert job.chapter_id == chapter_ids[0]
        active = session.scalars(
            select(Job).where(Job.type == "download_chapter", Job.status.in_(("queued", "running")))
        ).all()
        assert len(active) == 1
        assert json.loads(series.auto_download_queue) == chapter_ids[1:]
        session.flush()

    with db.session() as session:
        job = session.get(Job, active[0].id)
        job.status = "succeeded"
        chapter = session.get(Chapter, chapter_ids[0])
        chapter.raw_status = "ready"
        chapter.raw_path = "ready"
        session.flush()
        series = session.get(Series, series.id)
        next_job = promote_next_auto_download(session, series)
        assert next_job is not None
        assert next_job.chapter_id == chapter_ids[1]
        queued = session.scalars(
            select(Job).where(Job.type == "download_chapter", Job.status == "queued")
        ).all()
        assert len(queued) == 1
