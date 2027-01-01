from __future__ import annotations

import logging
import threading
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from . import __version__
from .cleanlist.api import CleanlistState, router as cleanlist_router
from .config import Config
from .db import Database
from .errors import AppError, NotFoundError
from .frontend_build import rebuild_frontends
from .library import (
    LibraryError,
    chapter_dir_existing,
    clean_project_id_for_uid,
    cleanup_tmp,
    consolidate_all_source_dirs,
    ensure_within_root,
    resolve_library_root,
    scan_library,
    sync_series_chapter_sources,
    tracker_outside_paths,
)
from .library_api import router as library_router
from .migrations import run_migrations
from .models import AppSetting, Chapter, CheckRun, Job, Series, SeriesLink
from .series_meta import router as series_meta_router
from scanlate.discovery.api import router as discovery_router
from scanlate.library.review_api import router as review_router
from scanlate.library.volumes_api import router as volumes_router
from scanlate.system_api import router as system_router
from .parsing import PLATFORM_NAMES, jst_today
from .schemas import (
    AttachRawRequest,
    BrowserOpenRequest,
    ChapterCreate,
    ChapterUpdate,
    DownloadOptions,
    ImportApplyRequest,
    ImportTextRequest,
    SeriesCreate,
    SeriesOrderUpdate,
    SeriesUpdate,
    SettingsUpdate,
)
from .services.downloads import attach_raw_folder
from .services.jobs import (
    cancel_all_jobs,
    cancel_job,
    delete_failed_job,
    enqueue_check,
    enqueue_check_all,
    enqueue_download,
    retry_job,
)
from .services.monitoring import serialize_source_check
from .services.tracker import (
    apply_import,
    create_chapter,
    create_series,
    delete_chapter,
    delete_series,
    dismiss_check_error,
    get_chapter,
    get_series,
    preview_import,
    reorder_series,
    serialize_chapter,
    serialize_job,
    serialize_series_detail,
    serialize_series_summary,
    update_chapter,
    update_series,
)
from .settings import get_settings, update_settings
from .stitch_api import router as stitch_router
from .worker import BackgroundWorker
from scanlate.upscaler.api import router as upscaler_router
from scanlate.upscaler.manager import UpscalerState

logger = logging.getLogger(__name__)


def _series_title(series: Series) -> str:
    return series.title_ru or series.title_original


def _job_payloads(session, jobs: list[Job]) -> list[dict[str, Any]]:
    series_ids = {job.series_id for job in jobs if job.series_id is not None}
    chapter_ids = {job.chapter_id for job in jobs if job.chapter_id is not None}
    series_map = {
        s.id: s
        for s in session.scalars(select(Series).where(Series.id.in_(series_ids))).all()
    } if series_ids else {}
    chapter_map = {
        c.id: c
        for c in session.scalars(select(Chapter).where(Chapter.id.in_(chapter_ids))).all()
    } if chapter_ids else {}
    result = []
    for job in jobs:
        item = serialize_job(job)
        series = series_map.get(job.series_id) if job.series_id else None
        chapter = chapter_map.get(job.chapter_id) if job.chapter_id else None
        item["series_title"] = _series_title(series) if series else None
        item["platform"] = series.platform if series else None
        item["chapter_label"] = chapter.label if chapter else None
        result.append(item)
    return result


def _task_payload(series: Series, chapter: Chapter) -> dict[str, Any]:
    item = serialize_chapter(chapter)
    item.update(
        {
            "series_title": _series_title(series),
            "title_original": series.title_original,
            "platform": series.platform,
            "platform_name": PLATFORM_NAMES.get(series.platform, series.platform),
        }
    )
    return item


def _heal_series_chapter_sources(session, root: Path, series: Series) -> None:
    """Чинит рассинхрон глав: папка на диске есть, а в БД глава «не скачана»."""
    if not series.chapters:
        return
    sync_series_chapter_sources(session, root, series)


def _attach_series_translation_links(session, detail: dict[str, Any]) -> None:
    """Добавляет к детали серии id переводчика и ссылки на этапы глав."""
    from scanlate.translator.models import TranslatorTitle
    from .models import ChapterLink

    series_id = int(detail["id"])
    series_uid = detail.get("uid")
    translator_title_id = None
    if series_uid:
        series_link = session.get(SeriesLink, series_uid)
        if series_link is not None:
            translator_title_id = int(series_link.translator_title_id)
    if translator_title_id is None:
        title = session.scalar(
            select(TranslatorTitle).where(TranslatorTitle.canonical_series_id == series_id)
        )
        if title is not None:
            translator_title_id = int(title.id)
    detail["translator_title_id"] = translator_title_id

    chapter_ids = [int(ch["id"]) for ch in detail.get("chapters", [])]
    links = {}
    if chapter_ids:
        rows = session.scalars(
            select(ChapterLink).where(ChapterLink.tracker_chapter_id.in_(chapter_ids))
        ).all()
        links = {int(row.tracker_chapter_id): int(row.translator_chapter_id) for row in rows}
    for chapter in detail.get("chapters", []):
        chapter["translator_title_id"] = translator_title_id
        chapter["translator_chapter_id"] = links.get(int(chapter["id"]))
        uid = chapter.get("uid")
        if uid:
            chapter["clean_project_id"] = clean_project_id_for_uid(str(uid))


def _recent_check_runs(session, series_id: int, limit: int = 10) -> list[dict[str, Any]]:
    runs = session.scalars(
        select(CheckRun).where(CheckRun.series_id == series_id).order_by(CheckRun.checked_at.desc(), CheckRun.id.desc()).limit(limit)
    ).all()
    return [serialize_source_check(run) for run in runs]


def _dashboard(session) -> dict[str, Any]:
    series_list = list(
        session.scalars(select(Series).options(selectinload(Series.chapters)).order_by(Series.id)).all()
    )
    active_jobs = list(
        session.scalars(
            select(Job).where(Job.status.in_(("queued", "running", "cancelling"))).order_by(Job.id)
        ).all()
    )
    failed_jobs = list(
        session.scalars(select(Job).where(Job.status == "failed").order_by(Job.finished_at.desc(), Job.id.desc()).limit(5)).all()
    )

    awaiting_translation: list[tuple[Series, Chapter]] = []
    awaiting_publish: list[tuple[Series, Chapter]] = []
    recent_releases: list[tuple[Series, Chapter]] = []
    upcoming: list[dict[str, Any]] = []
    problems = []

    counts = {
        "released": 0,
        "downloaded": 0,
        "translated": 0,
        "published": 0,
        "awaiting_translation": 0,
        "awaiting_publish": 0,
    }
    for series in series_list:
        summary = serialize_series_summary(series)
        if summary["next_release"] and summary["next_release"]["date"] >= jst_today():
            upcoming.append({"series": summary, "next_release": summary["next_release"]})
        if series.last_check_status == "error":
            problems.append(summary)
        for chapter in series.chapters:
            if chapter.released:
                counts["released"] += 1
                recent_releases.append((series, chapter))
            if chapter.downloaded:
                counts["downloaded"] += 1
            if chapter.translated:
                counts["translated"] += 1
            if chapter.published:
                counts["published"] += 1
            if chapter.released and not chapter.translated:
                counts["awaiting_translation"] += 1
                awaiting_translation.append((series, chapter))
            if chapter.translated and not chapter.published:
                counts["awaiting_publish"] += 1
                awaiting_publish.append((series, chapter))

    def by_release(item: tuple[Series, Chapter]):
        _, chapter = item
        return (chapter.released_at or date.min, chapter.first_seen_at or chapter.created_at, chapter.number or 0, chapter.id)

    awaiting_translation.sort(key=by_release, reverse=True)
    recent_releases.sort(key=by_release, reverse=True)
    awaiting_publish.sort(
        key=lambda item: (item[1].translated_at or date.min, item[1].released_at or date.min, item[1].id),
        reverse=True,
    )
    upcoming.sort(key=lambda item: item["next_release"]["date"])

    return {
        "stats": {
            "series": len(series_list),
            "released": counts["released"],
            "downloaded": counts["downloaded"],
            "translated": counts["translated"],
            "published": counts["published"],
            "awaiting_translation": counts["awaiting_translation"],
            "awaiting_publish": counts["awaiting_publish"],
            "tracked": sum(1 for s in series_list if s.is_tracked),
            "active_jobs": len(active_jobs),
            "problems": len(problems),
        },
        "awaiting_translation": [_task_payload(s, c) for s, c in awaiting_translation[:30]],
        "awaiting_publish": [_task_payload(s, c) for s, c in awaiting_publish[:30]],
        "recent_releases": [_task_payload(s, c) for s, c in recent_releases[:10]],
        "upcoming": upcoming[:20],
        "problems": problems,
        "active_jobs": _job_payloads(session, active_jobs),
        "failed_jobs": _job_payloads(session, failed_jobs),
    }


def create_app(config: Config | None = None, *, start_worker: bool = True, migrate: bool = True) -> FastAPI:
    cfg = config or Config.from_env()
    db = Database(cfg.db_url)
    worker = BackgroundWorker(db, cfg)
    cleanlist = CleanlistState(cfg)
    upscaler = UpscalerState(cfg, db)
    worker.upscaler = upscaler
    dist = cfg.frontend_dist.resolve() if cfg.frontend_dist and cfg.frontend_dist.is_dir() else None
    clean_static = cleanlist.config.static_dir

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        if migrate:
            run_migrations(cfg.db_url)
        else:
            db.create_all()
        # Проверка путей библиотеки на старте: пути вне корня — явная ошибка
        # в логах и в API, а не тихое использование.
        active_root = cfg.library_root
        try:
            with db.session() as session:
                active_root = resolve_library_root(session, cfg)
                cleanlist.set_library_root(active_root)
                violations = tracker_outside_paths(session, active_root)
                if violations:
                    logger.error(
                        "Пути вне библиотеки %s: %s (например, глава %s: %s)",
                        active_root,
                        len(violations),
                        violations[0]["id"],
                        violations[0]["path"],
                    )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось проверить пути библиотеки на старте: %s", exc)
        # Очистка tmp должна выполниться до запуска фоновых задач, иначе она
        # может удалить временные файлы уже стартовавших заданий.
        try:
            cleanup_tmp(active_root)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось очистить tmp библиотеки: %s", exc)
        # Обслуживание библиотеки (полный обход серий/глав, legacy-миграция,
        # сворачивание этапов) не должно блокировать открытие UI.
        # Выполняем его в фоне и только один раз для данной версии раскладки.
        def _deferred_library_maintenance() -> None:
            maintenance_version = "2026-12-29"
            try:
                need_layout = True
                with db.session() as session:
                    row = session.get(AppSetting, "library_maintenance_version")
                    if row is not None and row.value == maintenance_version:
                        need_layout = False
                if need_layout:
                    try:
                        db_url = str(cfg.db_url)
                        if db_url.startswith("sqlite:///"):
                            db_file = Path(db_url[len("sqlite:///"):])
                            if db_file.is_file() and db_file.name != ":memory:":
                                from scanlate.library.migration import migrate_structure

                                migrated = migrate_structure(db_file, active_root, apply=True)
                                summary = migrated.get("summary") or {}
                                if summary.get("chapters_changed"):
                                    logger.info(
                                        "Legacy-раскладка библиотеки перенесена: глав %s, папок translation обновлено %s",
                                        summary.get("chapters_changed"),
                                        summary.get("translator_folder_updates", 0),
                                    )
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось мигрировать legacy-раскладку библиотеки: %s", exc)
                    try:
                        with db.session() as session:
                            consolidated = consolidate_all_source_dirs(session, active_root)
                            if consolidated.get("chapters") or consolidated.get("volumes"):
                                logger.info(
                                    "Старые папки этапов свёрнуты в raw: глав %s, томов %s",
                                    consolidated.get("chapters"),
                                    consolidated.get("volumes"),
                                )
                            row = session.get(AppSetting, "library_maintenance_version")
                            if row is None:
                                session.add(AppSetting(key="library_maintenance_version", value=maintenance_version))
                            else:
                                row.value = maintenance_version
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("Не удалось свернуть старые папки этапов в raw: %s", exc)
            except Exception as exc:  # noqa: BLE001
                logger.warning("Ошибка фонового обслуживания библиотеки: %s", exc)

        try:
            from scanlate.changelog import maybe_handle_version_change

            maybe_handle_version_change(cfg.base_dir, cfg.data_dir, __version__)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось обработать смену версии: %s", exc)
        threading.Thread(
            target=_deferred_library_maintenance,
            name="library-maintenance",
            daemon=True,
        ).start()
        if start_worker:
            worker.start()
        try:
            yield
        finally:
            upscaler.shutdown()
            cleanlist.shutdown()
            worker.stop()
            db.dispose()

    application = FastAPI(title="Manga Tracker", version=__version__, lifespan=lifespan)
    application.state.config = cfg
    application.state.db = db
    application.state.worker = worker
    application.state.cleanlist = cleanlist
    application.state.upscaler = upscaler
    application.include_router(series_meta_router)
    application.include_router(discovery_router)
    application.include_router(cleanlist_router)
    application.include_router(stitch_router)
    application.include_router(library_router)
    application.include_router(volumes_router)
    application.include_router(review_router)
    application.include_router(upscaler_router)
    application.include_router(system_router)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(AppError)
    async def handle_app_error(_request: Request, exc: AppError):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    # ------------------------------------------------------------------ #
    # Служебные
    # ------------------------------------------------------------------ #
    @application.get("/api/health")
    def health():
        return {"status": "ok", "version": __version__}

    @application.get("/api/settings")
    def read_settings(request: Request):
        with request.app.state.db.session() as session:
            return get_settings(session, request.app.state.config)

    @application.patch("/api/settings")
    def patch_settings(payload: SettingsUpdate, request: Request):
        from scanlate.library import relocate_library_root

        with request.app.state.db.session() as session:
            patch = payload.model_dump(exclude_unset=True)
            if "library_root" in payload.model_fields_set and patch.get("library_root"):
                relocated = relocate_library_root(
                    session,
                    request.app.state.config,
                    patch["library_root"],
                    move_contents=True,
                )
                patch["library_root"] = relocated["new_root"]
            values = update_settings(
                session,
                request.app.state.config,
                patch,
            )
            if "library_root" in payload.model_fields_set:
                request.app.state.cleanlist.set_library_root(
                    resolve_library_root(session, request.app.state.config)
                )
            return values

    @application.post("/api/frontend/rebuild")
    def rebuild_frontend(request: Request):
        return rebuild_frontends(request.app.state.config.base_dir)

    @application.post("/api/browser/open")
    def open_browser_window(payload: BrowserOpenRequest, request: Request):
        url = payload.url.strip()
        if not url.startswith(("http://", "https://")):
            raise AppError("Ссылка должна начинаться с http:// или https://")
        opened = request.app.state.worker.open_login_browser(url)
        if not opened:
            return {"opened": False, "message": "Окно входа уже открыто. Закройте его, чтобы продолжить фоновые задачи."}
        return {
            "opened": True,
            "message": "Окно браузера открыто. Войдите на сайт и закройте окно — сессия сохранится в профиле.",
        }

    # ------------------------------------------------------------------ #
    # Дашборд
    # ------------------------------------------------------------------ #
    @application.get("/api/dashboard")
    def dashboard(request: Request):
        with request.app.state.db.session() as session:
            return _dashboard(session)

    # ------------------------------------------------------------------ #
    # Тайтлы
    # ------------------------------------------------------------------ #
    @application.get("/api/series")
    def api_list_series(request: Request):
        with request.app.state.db.session() as session:
            items = list(
                session.scalars(select(Series).options(selectinload(Series.chapters)).order_by(Series.id)).all()
            )
            return [serialize_series_summary(series) for series in items]

    @application.post("/api/series", status_code=201)
    def api_create_series(payload: SeriesCreate, request: Request):
        with request.app.state.db.session() as session:
            series = create_series(session, payload)
            session.flush()
            return serialize_series_detail(series)

    @application.put("/api/series/order")
    def api_reorder_series(payload: SeriesOrderUpdate, request: Request):
        with request.app.state.db.session() as session:
            reorder_series(session, payload.ids)
            return {"ok": True}

    @application.post("/api/check-all")
    def api_check_all(request: Request):
        with request.app.state.db.session() as session:
            jobs, created = enqueue_check_all(session)
            session.flush()
            return {"created": created, "jobs": _job_payloads(session, jobs)}

    @application.post("/api/series/{series_id}/download-all-raw")
    def api_download_all_raw(series_id: int, request: Request):
        with request.app.state.db.session() as session:
            series = session.scalar(
                select(Series).options(selectinload(Series.chapters)).where(Series.id == series_id)
            )
            if series is None:
                raise NotFoundError("Тайтл не найден")
            if series.platform == "other":
                raise AppError("Скачивание raw для этой площадки не поддерживается")
            jobs: list[Job] = []
            skipped = 0
            ordered = sorted(
                series.chapters,
                key=lambda ch: (not ch.released, ch.number is None, ch.number or 0.0, ch.id),
            )
            for chapter in ordered:
                if not chapter.released:
                    continue
                if chapter.raw_status in ("ready", "queued", "downloading"):
                    skipped += 1
                    continue
                if chapter.access_status in ("locked", "expired"):
                    skipped += 1
                    continue
                try:
                    jobs.append(enqueue_download(session, chapter.id))
                except AppError:
                    skipped += 1
            session.flush()
            return {
                "created": len(jobs),
                "skipped": skipped,
                "jobs": _job_payloads(session, jobs),
            }

    @application.post("/api/series/{series_id}/cover")
    def api_upload_series_cover(series_id: int, request: Request, file: UploadFile = File(...)):
        from .library import ensure_series_dir, ensure_within_root, resolve_library_root
        from scanlate.library.paths import file_version_token

        allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in allowed:
            raise AppError("Поддерживаются изображения: jpg, jpeg, png, webp, gif, avif, bmp")
        data = file.file.read()
        if not data:
            raise AppError("Файл обложки пуст")
        if len(data) > 25 * 1024 * 1024:
            raise AppError("Файл обложки слишком большой (максимум 25 МБ)")
        with request.app.state.db.session() as session:
            series = get_series(session, series_id)
            root = resolve_library_root(session, request.app.state.config)
            series_dir = ensure_series_dir(session, root, series, create=True)
            cover_dir = ensure_within_root(series_dir / "cover", root)
            cover_dir.mkdir(parents=True, exist_ok=True)
            target = ensure_within_root(cover_dir / f"cover{suffix}", root)
            old_files = [
                path
                for path in cover_dir.iterdir()
                if path.is_file() and path != target and path.suffix.lower() in allowed
            ]
            tmp_target = cover_dir / f".cover-upload{suffix}"
            tmp_target.write_bytes(data)
            tmp_target.replace(target)
            for old in old_files:
                try:
                    old.unlink()
                except OSError:
                    pass
            series.cover_url = f"/api/series/{series.id}/cover?v={file_version_token(target)}"
            session.flush()
            result = serialize_series_detail(series)
            result["checks"] = _recent_check_runs(session, series.id)
            return result

    @application.get("/api/series/{series_id}/cover")
    def api_get_series_cover(series_id: int, request: Request):
        from scanlate.library.core import _resolve_series_dir

        allowed = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp"}
        with request.app.state.db.session() as session:
            series = get_series(session, series_id)
            root = resolve_library_root(session, request.app.state.config)
            index = scan_library(root)
            series_dir = _resolve_series_dir(root, index, series, create=False, session=session)
            if series_dir is None:
                raise NotFoundError("Обложка тайтла не найдена")
            cover_dir = series_dir / "cover"
            if not cover_dir.is_dir():
                raise NotFoundError("Обложка тайтла не найдена")
            files = sorted(
                path
                for path in cover_dir.iterdir()
                if path.is_file() and path.suffix.lower() in allowed
            )
            if not files:
                raise NotFoundError("Обложка тайтла не найдена")
            return FileResponse(files[0], headers={"Cache-Control": "no-cache"})

    @application.get("/api/series/{series_id}")
    def api_get_series(series_id: int, request: Request):
        with request.app.state.db.session() as session:
            series = session.scalar(
                select(Series).options(selectinload(Series.chapters)).where(Series.id == series_id)
            )
            if series is None:
                raise NotFoundError("Тайтл не найден")
            _heal_series_chapter_sources(
                session, resolve_library_root(session, request.app.state.config), series
            )
            result = serialize_series_detail(series)
            result["checks"] = _recent_check_runs(session, series.id)
            _attach_series_translation_links(session, result)
            return result

    @application.patch("/api/series/{series_id}")
    def api_update_series(series_id: int, payload: SeriesUpdate, request: Request):
        from .errors import ConflictError
        from .library import rename_series_folder

        with request.app.state.db.session() as session:
            series = get_series(session, series_id)
            old_name = (series.title_ru or "").strip() or (series.title_original or "").strip()
            update_series(session, series, payload)
            session.flush()
            new_name = (series.title_ru or "").strip() or (series.title_original or "").strip()
            if new_name and new_name != old_name:
                # Незавершённые задачи и активный апскейл/ретушь блокируют перенос папки.
                active_job = session.scalar(
                    select(Job)
                    .where(
                        Job.series_id == series.id,
                        Job.status.in_(("queued", "running", "cancelling")),
                    )
                    .limit(1)
                )
                if active_job is not None:
                    raise ConflictError(
                        "Нельзя переименовать проект, пока по нему есть незавершённые задачи"
                    )
                active_upscale = request.app.state.upscaler.active()
                if active_upscale and int(active_upscale.get("series_id") or 0) == int(series.id):
                    raise ConflictError(
                        "Идёт апскейл главы/тома этого проекта — дождитесь окончания"
                    )
                try:
                    clean_active = request.app.state.cleanlist.jobs.active()
                except Exception:
                    clean_active = None
                root = resolve_library_root(session, request.app.state.config)
                if clean_active:
                    from .library import scan_library
                    from .library.core import _resolve_series_dir

                    series_dir = _resolve_series_dir(root, scan_library(root), series, create=False)
                    project = None
                    try:
                        project = request.app.state.cleanlist.store.get_project(clean_active["project_id"])
                    except Exception:
                        project = None
                    project_path = str((project or {}).get("output_dir") or "")
                    if project_path and project_path.startswith(str(series_dir)):
                        raise ConflictError("Идёт чистка сканов этого проекта — дождитесь окончания")
                rename_series_folder(session, root, series, new_name)
            session.flush()
            session.refresh(series)
            return serialize_series_detail(series)

    @application.delete("/api/series/{series_id}")
    def api_delete_series(series_id: int, request: Request):
        with request.app.state.db.session() as session:
            delete_series(session, series_id)
            return {"ok": True}

    @application.delete("/api/series/{series_id}/check-error")
    def api_dismiss_check_error(series_id: int, request: Request):
        with request.app.state.db.session() as session:
            dismiss_check_error(session, series_id)
            return {"ok": True}

    @application.post("/api/series/{series_id}/check")
    def api_check_series(series_id: int, request: Request):
        with request.app.state.db.session() as session:
            job = enqueue_check(session, series_id)
            session.flush()
            return _job_payloads(session, [job])[0]

    @application.post("/api/series/{series_id}/chapters", status_code=201)
    def api_create_chapter(series_id: int, payload: ChapterCreate, request: Request):
        with request.app.state.db.session() as session:
            chapter = create_chapter(session, series_id, payload)
            session.flush()
            return serialize_chapter(chapter)

    # ------------------------------------------------------------------ #
    # Главы
    # ------------------------------------------------------------------ #
    @application.patch("/api/chapters/{chapter_id}")
    def api_update_chapter(chapter_id: int, payload: ChapterUpdate, request: Request):
        with request.app.state.db.session() as session:
            chapter = get_chapter(session, chapter_id)
            update_chapter(session, chapter, payload)
            session.flush()
            session.refresh(chapter)
            return serialize_chapter(chapter)

    @application.delete("/api/chapters/{chapter_id}")
    def api_delete_chapter(chapter_id: int, request: Request):
        with request.app.state.db.session() as session:
            chapter = get_chapter(session, chapter_id)
            delete_chapter(session, chapter)
            return {"ok": True}

    @application.post("/api/chapters/{chapter_id}/download")
    def api_download_chapter(
        chapter_id: int, request: Request, payload: DownloadOptions | None = None
    ):
        overwrite = bool(payload.overwrite) if payload is not None else False
        with request.app.state.db.session() as session:
            job = enqueue_download(session, chapter_id, overwrite=overwrite)
            session.flush()
            return _job_payloads(session, [job])[0]

    @application.post("/api/chapters/{chapter_id}/open-folder")
    def api_open_chapter_folder(chapter_id: int, request: Request):
        from .stitch_api import _open_in_explorer

        with request.app.state.db.session() as session:
            chapter = get_chapter(session, chapter_id)
            root = resolve_library_root(session, request.app.state.config)
            target: Path | None = None
            if chapter.raw_path:
                try:
                    candidate = ensure_within_root(Path(chapter.raw_path), root)
                    if candidate.exists():
                        target = candidate
                except LibraryError:
                    target = None
            if target is None:
                index = scan_library(root)
                cdir = chapter_dir_existing(root, chapter, index, session=session)
                if cdir is not None:
                    raw_dir = cdir / "raw"
                    target = raw_dir if raw_dir.is_dir() else cdir
        if target is None:
            raise NotFoundError("Папка главы ещё не создана")
        _open_in_explorer(target)
        return {"ok": True, "path": str(target)}

    @application.post("/api/chapters/{chapter_id}/attach-raw")
    def api_attach_raw(chapter_id: int, payload: AttachRawRequest, request: Request):
        from .library import connect_chapter_to_translation

        with request.app.state.db.session() as session:
            root = resolve_library_root(session, request.app.state.config)
            chapter = get_chapter(session, chapter_id)
            attach_raw_folder(session, chapter, payload.path, request.app.state.config)
            connect_chapter_to_translation(
                session, root, chapter.id, mode="without_upscale"
            )
            session.flush()
            return serialize_chapter(chapter)

    @application.post("/api/chapters/{chapter_id}/ensure-translation")
    def api_ensure_translation(
        chapter_id: int,
        request: Request,
        mode: str = Query(default="auto"),
    ):
        """Подключает главу к переводу: auto | after_upscale | without_upscale."""
        from .library import connect_chapter_to_translation

        with request.app.state.db.session() as session:
            root = resolve_library_root(session, request.app.state.config)
            try:
                return connect_chapter_to_translation(session, root, chapter_id, mode=mode)
            except LookupError as exc:
                raise NotFoundError(str(exc)) from exc
            except ValueError as exc:
                raise AppError(str(exc)) from exc

    # ------------------------------------------------------------------ #
    # Задачи
    # ------------------------------------------------------------------ #
    @application.get("/api/jobs")
    def api_jobs(request: Request, limit: int = Query(default=50, ge=1, le=200)):
        with request.app.state.db.session() as session:
            jobs = list(session.scalars(select(Job).order_by(Job.id.desc()).limit(limit)).all())
            return _job_payloads(session, jobs)

    @application.post("/api/jobs/cancel-all")
    def api_cancel_all_jobs(request: Request):
        with request.app.state.db.session() as session:
            jobs = cancel_all_jobs(session)
            session.flush()
            return {"cancelled": len(jobs), "jobs": _job_payloads(session, jobs)}

    @application.post("/api/jobs/{job_id}/cancel")
    def api_cancel_job(job_id: int, request: Request):
        with request.app.state.db.session() as session:
            job = cancel_job(session, job_id)
            session.flush()
            return _job_payloads(session, [job])[0]

    @application.post("/api/jobs/{job_id}/retry")
    def api_retry_job(job_id: int, request: Request):
        with request.app.state.db.session() as session:
            job = retry_job(session, job_id)
            session.flush()
            return _job_payloads(session, [job])[0]

    @application.delete("/api/jobs/{job_id}")
    def api_delete_failed_job(job_id: int, request: Request):
        with request.app.state.db.session() as session:
            delete_failed_job(session, job_id)
            return {"ok": True}

    # ------------------------------------------------------------------ #
    # Импорт
    # ------------------------------------------------------------------ #
    @application.post("/api/import/preview")
    def api_import_preview(payload: ImportTextRequest, request: Request):
        with request.app.state.db.session() as session:
            return {"candidates": preview_import(session, payload.text)}

    @application.post("/api/import/apply")
    def api_import_apply(payload: ImportApplyRequest, request: Request):
        with request.app.state.db.session() as session:
            created, skipped = apply_import(session, payload.text)
            jobs: list[Job] = []
            if payload.enqueue_checks:
                for series in created:
                    try:
                        jobs.append(enqueue_check(session, series.id))
                    except AppError:
                        pass
            session.flush()
            return {
                "created": [serialize_series_summary(series) for series in created],
                "skipped": skipped,
                "jobs": _job_payloads(session, jobs),
            }

    def _ongoing_file(request: Request) -> str:
        path = request.app.state.config.base_dir / "Онгоинги.txt"
        if not path.is_file():
            raise NotFoundError("Файл «Онгоинги.txt» не найден в корне проекта")
        return path.read_text(encoding="utf-8-sig")

    @application.post("/api/import/ongoing/preview")
    def api_import_ongoing_preview(request: Request):
        text = _ongoing_file(request)
        with request.app.state.db.session() as session:
            return {"filename": "Онгоинги.txt", "candidates": preview_import(session, text)}

    @application.post("/api/import/ongoing/apply")
    def api_import_ongoing_apply(request: Request):
        text = _ongoing_file(request)
        with request.app.state.db.session() as session:
            created, skipped = apply_import(session, text)
            jobs: list[Job] = []
            for series in created:
                try:
                    jobs.append(enqueue_check(session, series.id))
                except AppError:
                    pass
            session.flush()
            return {
                "created": [serialize_series_summary(series) for series in created],
                "skipped": skipped,
                "jobs": _job_payloads(session, jobs),
            }

    # ------------------------------------------------------------------ #
    # Статика React и встроенная студия ретуши
    # ------------------------------------------------------------------ #
    if dist is not None:
        assets = dist / "assets"
        if assets.is_dir():
            application.mount("/assets", StaticFiles(directory=str(assets)), name="assets")

    if clean_static.is_dir():
        application.mount("/clean/static", StaticFiles(directory=str(clean_static)), name="clean-static")

    # Студия ретуши встроена в общую оболочку React-маршрутом /clean,
    # а её статический интерфейс отдаётся внутри iframe по /clean/studio/.
    @application.get("/clean/studio", include_in_schema=False)
    @application.get("/clean/studio/", include_in_schema=False)
    def serve_cleanlist():
        index = clean_static / "index.html"
        if index.is_file():
            return FileResponse(
                index,
                media_type="text/html; charset=utf-8",
                headers={"Cache-Control": "no-cache"},
            )
        return JSONResponse(status_code=503, content={"detail": "Интерфейс студии ретуши не найден."})

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        if full_path.startswith("api/") or full_path == "api":
            return JSONResponse(status_code=404, content={"detail": "API endpoint не найден"})
        if dist is not None:
            candidate = (dist / full_path).resolve()
            if full_path and candidate.is_file() and candidate.is_relative_to(dist):
                return FileResponse(candidate)
            index = dist / "index.html"
            if index.is_file():
                return FileResponse(index, headers={"Cache-Control": "no-store"})
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Интерфейс ещё не собран. Выполните: cd frontend\\web && npm install && npm run build, затем перезапустите приложение."
            },
        )

    return application


app = create_app()
