from __future__ import annotations

import json
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..config import Config
from ..db import Database, run_with_db_retry
from ..downloaders import DownloadRequest, get_downloader
from ..downloaders.base import ProgressCallback
from ..errors import AppError, ConflictError, JobCancelled, LockedContentError, NotFoundError
from ..library import (
    cleanup_tmp,
    effective_library_root,
    ensure_chapter_dir,
    ensure_tmp_dir,
    ensure_within_root,
    planned_chapter_dir,
    refresh_chapter_sidecar,
    resolve_library_root,
    stage_dir,
)
from ..models import Chapter, Job, Series, utcnow
from ..parsing import detect_platform
from ..sources import AdapterContext
from .tracker import (
    list_directory_images,
    sha256_file,
)

logger = logging.getLogger(__name__)


def get_chapter_snapshot(session: Session, chapter_id: int) -> tuple[Series, Chapter]:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise NotFoundError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    if series is None:
        raise NotFoundError("Тайтл главы не найден")
    return series, chapter


def final_directory(
    session: Session,
    config: Config,
    series: Series,
    chapter: Chapter,
    *,
    root: str | Path | None = None,
) -> Path:
    """Папка raw главы в библиотеке: <library>/series/<...>/chapters/<...>/raw."""
    root_path = Path(root).expanduser().resolve() if root else resolve_library_root(session, config)
    chapter_dir = ensure_chapter_dir(session, root_path, chapter, series=series, create=True)
    target = ensure_within_root(stage_dir(chapter_dir, "raw"), root_path)
    return target


def temp_directory(config: Config, job_id: int, root: str | Path | None = None) -> Path:
    """Временная папка загрузки на том же томе библиотеки: <library>/.tmp/job-N."""
    root_path = Path(root).expanduser().resolve() if root else effective_library_root(config)
    return ensure_within_root(ensure_tmp_dir(root_path) / f"job-{job_id}", root_path)


def manifest_path(config: Config, chapter_id: int) -> Path:
    """Манифест raw хранится на SSD, чтобы не засорять папку raw в библиотеке."""
    return config.data_dir / "raw_manifests" / str(chapter_id) / "manifest.json"


def _write_manifest(
    manifest_file: Path,
    request: DownloadRequest,
    pages: list[Path],
    adapter: str,
    warnings: list[str],
) -> None:
    page_entries = []
    for path in sorted(pages, key=lambda p: p.name):
        page_entries.append(
            {
                "file": path.name,
                "size": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    manifest = {
        "version": 1,
        "series": {
            "id": request.series_id,
            "title": request.series_title,
            "source_url": request.series_url,
        },
        "chapter": {
            "id": request.chapter_id,
            "external_id": request.external_id,
            "number": request.number,
            "label": request.label,
            "source_url": request.chapter_url,
        },
        "adapter": adapter,
        "downloaded_at": utcnow().isoformat(),
        "page_count": len(page_entries),
        "pages": page_entries,
        "warnings": warnings,
    }
    manifest_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = manifest_file.with_name(f".{manifest_file.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, manifest_file)


def _raw_fingerprint(folder: Path) -> str | None:
    from ..library import _file_fingerprint

    return _file_fingerprint(folder)


def execute_download(
    db: Database,
    context: AdapterContext,
    job_id: int,
    progress: ProgressCallback,
) -> str:
    """Скачивает главу во временную папку в <library>/.tmp, переносит в <chapter>/raw."""
    with db.session() as session:
        job = session.get(Job, job_id)
        if job is None or job.chapter_id is None:
            raise AppError("Задача скачивания не найдена")
        if job.type != "download_chapter":
            raise AppError("Задача не является скачиванием главы")
        series, chapter = get_chapter_snapshot(session, job.chapter_id)
        root = resolve_library_root(session, context.config)
        chapter_platform = series.platform
        if chapter.official_url:
            detected_platform = detect_platform(chapter.official_url)
            if detected_platform != "other":
                chapter_platform = detected_platform
        request = DownloadRequest(
            series_id=series.id,
            series_title=series.title_ru or series.title_original,
            chapter_id=chapter.id,
            platform=chapter_platform,
            external_id=chapter.external_id,
            chapter_url=chapter.official_url,
            series_url=series.source_url,
            number=chapter.number,
            label=chapter.label,
            context=context,
        )
        fallback_url = chapter.fallback_url
        chapter_id = chapter.id
        overwrite = False
        if job.payload:
            try:
                overwrite = bool(json.loads(job.payload).get("overwrite"))
            except (TypeError, ValueError):
                overwrite = False
        # Папку главы создаём только после успешного скачивания (лениво).
        planned_dir = planned_chapter_dir(session, root, chapter, series=series)
        target_dir = ensure_within_root(stage_dir(planned_dir, "raw"), root)
        temp_dir = temp_directory(context.config, job_id, root=root)
        manifest_file = manifest_path(context.config, chapter_id)
        had_existing_raw = target_dir.exists() and any(target_dir.iterdir())

    def set_raw(**fields: Any) -> None:
        def apply() -> None:
            with db.session() as session:
                current = session.get(Chapter, chapter_id)
                if current is not None:
                    for key, value in fields.items():
                        setattr(current, key, value)

        try:
            run_with_db_retry(apply, attempts=3, delay=0.5)
        except Exception as exc:  # noqa: BLE001 - статус главы не должен маскировать итог
            logger.warning("Не удалось обновить статус главы %s: %s", chapter_id, exc)

    if target_dir.exists() and any(target_dir.iterdir()) and not overwrite:
        message = f"Папка для raw уже существует: {target_dir}. Используйте перекачивание, удалите её или привяжите вручную."
        set_raw(raw_status="failed", raw_error=message)
        raise ConflictError(message)

    if temp_dir.exists():
        shutil.rmtree(temp_dir, ignore_errors=True)
    temp_dir.mkdir(parents=True, exist_ok=True)
    set_raw(raw_status="downloading", raw_error=None)

    try:
        attempts: list[DownloadRequest] = [request]
        if fallback_url and fallback_url != request.chapter_url:
            fallback_platform = detect_platform(fallback_url)
            if fallback_platform != "other":
                attempts.append(
                    DownloadRequest(
                        series_id=request.series_id,
                        series_title=request.series_title,
                        chapter_id=request.chapter_id,
                        platform=fallback_platform,
                        external_id=None,
                        chapter_url=fallback_url,
                        series_url=request.series_url,
                        number=request.number,
                        label=request.label,
                        context=request.context,
                    )
                )
        outcome = None
        last_error: Exception | None = None
        for index, attempt in enumerate(attempts):
            try:
                downloader = get_downloader(attempt.platform)
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                if index == len(attempts) - 1:
                    raise
                continue
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            temp_dir.mkdir(parents=True, exist_ok=True)
            try:
                if index > 0:
                    progress(6, f"Пробуем запасной источник ({attempt.platform})…")
                outcome = downloader.download(attempt, temp_dir, progress)
                request = attempt
                break
            except LockedContentError as exc:
                last_error = exc
                if index == len(attempts) - 1:
                    raise
                logger.info(
                    "Основной источник главы %s закрыт, пробуем запасной: %s",
                    chapter_id,
                    fallback_url,
                )
        if outcome is None:
            raise last_error or AppError("Не удалось скачать главу")
        progress(96, "Проверяем скачанные страницы…")
        pages = sorted(
            (p for p in temp_dir.iterdir() if p.is_file() and p.name != "manifest.json"),
            key=lambda p: p.name,
        )
        if not pages:
            raise AppError("Скачивание завершилось без страниц")
        from ..library import validate_image_files

        verification = validate_image_files(pages)
        if not verification["ok"]:
            raise AppError(
                "Скачанные файлы не прошли проверку: "
                + ", ".join((verification["missing"] + verification["invalid"])[:3])
            )
        # Теперь, когда страницы реально есть и проверены, материализуем папку главы и raw.
        with db.session() as prep_session:
            prep_chapter = prep_session.get(Chapter, chapter_id)
            prep_series = prep_session.get(Series, prep_chapter.series_id) if prep_chapter else None
            if prep_chapter is None or prep_series is None:
                raise AppError("Глава задачи была удалена")
            chapter_dir = ensure_chapter_dir(
                prep_session, root, prep_chapter, series=prep_series, create=True
            )
        target_dir = ensure_within_root(stage_dir(chapter_dir, "raw"), root)
        backup_dir: Path | None = None
        if target_dir.exists():
            if target_dir.is_dir() and any(target_dir.iterdir()):
                if not overwrite:
                    raise ConflictError(f"Папка для raw уже существует: {target_dir}")
                backup_dir = chapter_dir / f".raw-old-{uuid.uuid4().hex[:10]}"
                os.replace(str(target_dir), str(backup_dir))
            elif target_dir.is_dir():
                target_dir.rmdir()
            else:
                target_dir.unlink()
        ensure_within_root(target_dir, root)
        try:
            os.replace(str(temp_dir), str(target_dir))
        except Exception:
            if backup_dir is not None and backup_dir.exists() and not target_dir.exists():
                os.replace(str(backup_dir), str(target_dir))
            raise
        if backup_dir is not None and backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        moved_pages = sorted(
            (p for p in target_dir.iterdir() if p.is_file()), key=lambda p: p.name
        )
        try:
            _write_manifest(manifest_file, request, moved_pages, outcome.adapter, outcome.warnings)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Не удалось записать manifest raw на SSD: %s", exc)
    except JobCancelled:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if overwrite and had_existing_raw and target_dir.exists() and any(target_dir.iterdir()):
            set_raw(raw_status="ready", raw_error=None)
        else:
            set_raw(raw_status="none", raw_error=None)
        raise
    except Exception as exc:
        shutil.rmtree(temp_dir, ignore_errors=True)
        if isinstance(exc, LockedContentError):
            error_text = exc.detail
        elif isinstance(exc, (AppError,)):
            error_text = exc.detail
        else:
            error_text = f"{type(exc).__name__}: {exc}"
        preserved = bool(
            overwrite
            and had_existing_raw
            and target_dir.exists()
            and any(target_dir.iterdir())
        )
        if preserved:
            # Старый raw остался на месте — не сбрасываем главу в «ошибка».
            set_raw(raw_status="ready")
        else:
            set_raw(raw_status="failed", raw_error=error_text[:2000])
        raise

    def save_result() -> None:
        with db.session() as session:
            current = session.get(Chapter, chapter_id)
            if current is not None:
                from ..library import delete_stage_state, mark_chapter_downloaded, set_sidecar_operation

                mark_chapter_downloaded(
                    session,
                    current,
                    target_dir,
                    pages=outcome.pages,
                    source="downloader",
                    source_fingerprint=_raw_fingerprint(target_dir),
                    details={"files": outcome.pages, "adapter": outcome.adapter},
                )
                if overwrite:
                    # Новый raw заменяет старые страницы — прежние ретушь/апскейл
                    # больше не соответствуют содержимому папки.
                    for op_stage in ("retouch", "upscale"):
                        set_sidecar_operation(target_dir.parent, op_stage, False, root=root)
                        if current.uid:
                            delete_stage_state(session, current.uid, op_stage)
                series_row = session.get(Series, current.series_id)
                refresh_chapter_sidecar(
                    target_dir.parent,
                    root=root,
                    session=session,
                    chapter=current,
                    series=series_row,
                )

    run_with_db_retry(save_result, attempts=4, delay=0.5)
    return f"Скачано страниц: {outcome.pages} → {target_dir}"


def attach_raw_folder(session: Session, chapter: Chapter, path_value: str, config: Config) -> Chapter:
    source = Path(path_value.strip().strip('"')).expanduser()
    if not source.is_absolute():
        source = (config.base_dir / source).resolve()
    else:
        source = source.resolve()
    files = list_directory_images(source)
    if chapter.raw_status in ("queued", "downloading"):
        raise ConflictError("Для главы уже выполняется скачивание")
    series = session.get(Series, chapter.series_id)
    if series is None:
        raise NotFoundError("Тайтл главы не найден")
    root = resolve_library_root(session, config)
    chapter_dir = ensure_chapter_dir(session, root, chapter, series=series, create=True)
    target = ensure_within_root(stage_dir(chapter_dir, "raw"), root)

    same_folder = os.path.normcase(str(source)) == os.path.normcase(str(target))
    if not same_folder:
        if target.exists() and any(target.iterdir()):
            raise ConflictError(f"Папка для raw уже существует: {target}")
        tmp = ensure_tmp_dir(root) / f"attach-{chapter.id}-{uuid.uuid4().hex[:10]}"
        tmp.mkdir(parents=True, exist_ok=True)
        try:
            copied_files: list[Path] = []
            for file in files:
                shutil.copy2(file, tmp / file.name)
                copied_files.append(tmp / file.name)
            from ..library import validate_image_files

            verification = validate_image_files(copied_files)
            if not verification["ok"]:
                raise AppError(
                    "Скопированные страницы не прошли проверку: "
                    + ", ".join((verification["missing"] + verification["invalid"])[:3])
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.rmdir()
            ensure_within_root(target, root)
            os.replace(str(tmp), str(target))
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    from ..library import mark_chapter_downloaded

    mark_chapter_downloaded(
        session,
        chapter,
        target,
        pages=len(files),
        source="manual",
        source_fingerprint=_raw_fingerprint(target),
        details={"files": len(files), "source": "manual"},
    )
    session.flush()
    refresh_chapter_sidecar(
        chapter_dir,
        root=root,
        session=session,
        chapter=chapter,
        series=series,
    )
    return chapter


def cleanup_temp_dirs(config: Config, settings: dict[str, Any] | None = None) -> None:
    root = effective_library_root(config, settings)
    cleanup_tmp(root)
