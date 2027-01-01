"""Менеджер фоновых задач апскейла MangaJaNai.

Одна GPU-задача на процесс. Задача запускает headless-бэкенд во временную
папку ``<library>/.tmp/job-N``, читает прогресс, поддерживает остановку и
атомарно переносит готовые PNG в ``<chapter>/upscale``. Настройки, прогресс и
ошибки сохраняются в ``stage_states`` и в лог ``logs/upscaler/job-N.log``,
а не в папку этапа.
"""
from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from scanlate.core.gpu import GPU_LOCK
from scanlate.tracker.config import Config
from scanlate.tracker.db import Database
from scanlate.tracker.library import (
    chapter_dir_existing,
    ensure_tmp_dir,
    ensure_uid,
    ensure_volume_dir,
    ensure_within_root,
    list_library,
    list_volumes,
    refresh_chapter_sidecar,
    refresh_volume_sidecar,
    resolve_library_root,
    scan_library,
    set_stage_state,
    tmp_root,
)
from scanlate.library.operations import consolidate_source_dirs
from scanlate.library.paths import list_images as _source_images
from scanlate.library.core import set_sidecar_operation
from scanlate.tracker.models import Chapter, Series, Volume
from PIL import Image


def _image_size(path: str | Path | None) -> list[int] | None:
    if not path:
        return None
    try:
        with Image.open(path) as image:
            return [int(image.width), int(image.height)]
    except Exception:
        return None


def _compact_legacy_sources(session, entity_dir: Path, uid: str | None, entity: Any = None) -> None:
    """Свернуть старые папки retouch/upscale в raw перед запуском апскейла."""
    result = consolidate_source_dirs(entity_dir)
    if not result.get("changed"):
        return
    try:
        from scanlate.library.lifecycle import _remap_translator_pages

        _remap_translator_pages(session, result.get("path_map") or {})
    except Exception:  # noqa: BLE001
        pass
    for op_stage, applied in (result.get("operations") or {}).items():
        if applied and uid:
            set_stage_state(session, uid, op_stage, "ready")
    raw_files = _source_images(entity_dir / "raw")
    if entity is not None and hasattr(entity, "raw_path"):
        entity.raw_path = str(entity_dir / "raw")
        entity.raw_status = "ready"
        entity.raw_pages = len(raw_files)
        entity.downloaded = True
    set_sidecar_operation(entity_dir, "retouch", bool((result.get("operations") or {}).get("retouch")))
    set_sidecar_operation(entity_dir, "upscale", bool((result.get("operations") or {}).get("upscale")))


def _first_image_size(directory: str | Path | None) -> list[int] | None:
    if not directory:
        return None
    try:
        files = [
            p
            for p in Path(directory).iterdir()
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
        ]
    except OSError:
        return None
    if not files:
        return None
    files.sort(key=lambda p: p.name.lower())
    return _image_size(files[0])

from .backend import probe_upscaler
from .config import (
    DEFAULT_FORMAT,
    DEFAULT_PRESET,
    DEFAULT_PROFILE,
    DEFAULT_SCALE,
    UpscalerConflictError,
    UpscalerError,
    UpscalerNotFoundError,
)
from .runner import (
    build_command,
    expected_output_names,
    fingerprint_files,
    install_upscale_dir,
    list_images,
    preserve_output_channel_layouts,
    select_input,
)

logger = logging.getLogger("scanlate.upscaler")

ACTIVE_STATUSES = {"queued", "running", "cancelling"}

_INPUT_LINE_RE = re.compile(r"^(.+?\.(?:png|jpe?g|webp|bmp|tiff?)):\s+\d+x\d+", re.IGNORECASE)


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


def _rmtree(path: Path) -> None:
    try:
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)
    except OSError:
        pass


@dataclass
class UpscaleJob:
    id: str
    chapter_id: int
    chapter_uid: str
    chapter_label: str
    series_id: int
    series_title: str
    library_root: str
    chapter_dir: str
    input_stage: str
    input_dir: str
    input_files: list[str]
    total: int
    output_dir: str
    tmp_dir: str
    log_file: str
    exe_path: str
    model_dirs: list[str] = field(default_factory=list)
    input_resolution: list[int] | None = None
    source_fingerprint: str = ""
    profile: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_PROFILE))
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    completed: int = 0
    current_file: str | None = None
    error: str | None = None
    failures: list[dict[str, Any]] = field(default_factory=list)
    target_type: str = "chapter"
    volume_id: int | None = None
    cancel_requested: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event)
    process: Any = None
    thread: threading.Thread | None = None
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now = time.time()
            if self.status in ACTIVE_STATUSES:
                elapsed = max(0.0, now - (self.started_at or now))
            elif self.started_at and self.finished_at:
                elapsed = max(0.0, self.finished_at - self.started_at)
            else:
                elapsed = 0.0
            avg = (elapsed / self.completed) if self.completed > 0 and self.started_at else None
            remaining = max(0, self.total - self.completed)
            eta = (avg * remaining) if avg is not None and remaining > 0 and self.status in ACTIVE_STATUSES else None
            progress = round(self.completed / self.total, 4) if self.total else 0.0
            return {
                "id": self.id,
                "target_type": self.target_type,
                "target_id": self.volume_id if self.target_type == "volume" else self.chapter_id,
                "volume_id": self.volume_id,
                "chapter_id": self.chapter_id,
                "chapter_uid": self.chapter_uid,
                "chapter_label": self.chapter_label,
                "series_id": self.series_id,
                "series_title": self.series_title,
                "library_root": self.library_root,
                "chapter_dir": self.chapter_dir,
                "input_stage": self.input_stage,
                "input_dir": self.input_dir,
                "input_files": list(self.input_files),
                "total": self.total,
                "completed": self.completed,
                "failed": len(self.failures),
                "failures": list(self.failures[-20:]),
                "progress": progress,
                "progress_percent": round(progress * 100.0, 1),
                "current_file": self.current_file,
                "status": self.status,
                "output_dir": self.output_dir,
                "tmp_dir": self.tmp_dir,
                "log_file": self.log_file,
                "profile": dict(self.profile),
                "started_at": _iso(self.started_at),
                "finished_at": _iso(self.finished_at),
                "created_at": _iso(self.created_at),
                "elapsed_sec": round(elapsed, 2),
                "eta_sec": round(eta, 1) if eta is not None else None,
                "error": self.error,
                "cancel_requested": self.cancel_requested,
                "active": self.status in ACTIVE_STATUSES,
            }


class UpscalerState:
    """Состояние апскейлера на время жизни FastAPI-приложения."""

    def __init__(self, config: Config, db: Database) -> None:
        self.config = config
        self.db = db
        self._lock = threading.RLock()
        self._jobs: dict[str, UpscaleJob] = {}
        self._active_id: str | None = None
        self._last_id: str | None = None
        self._queue: deque[str] = deque()
        self._counter = 0
        self._probe_cache: dict[str, Any] | None = None
        self._probe_cache_at = 0.0
        self._probe_cache_ttl = 10.0

    # ------------------------------------------------------------------ system
    def _probe(self, exe: str | Path | None = None) -> dict[str, Any]:
        """Проба бэкенда с коротким кэшем: --version/--list-devices — это процессы."""
        if exe is not None:
            info = probe_upscaler(self.config, exe=exe)
            return dict(info)
        now = time.monotonic()
        with self._lock:
            if self._probe_cache is not None and (now - self._probe_cache_at) < self._probe_cache_ttl:
                return self._copy_probe(self._probe_cache)
        info = probe_upscaler(self.config)
        with self._lock:
            self._probe_cache = dict(info)
            self._probe_cache_at = time.monotonic()
        return info

    @staticmethod
    def _copy_probe(info: dict[str, Any]) -> dict[str, Any]:
        copied = dict(info)
        copied["devices"] = list(info.get("devices") or [])
        copied["model_dirs"] = list(info.get("model_dirs") or [])
        copied["profile_args"] = list(info.get("profile_args") or [])
        return copied

    def system_info(self) -> dict[str, Any]:
        info = self._copy_probe(self._probe())
        info["active_job"] = self.active()
        info["queue_count"] = len(self.queued())
        return info

    def list_chapters(
        self,
        root: str | Path,
        *,
        series_id: int | None = None,
    ) -> list[dict[str, Any]]:
        root_path = Path(root).expanduser().resolve(strict=False)
        with self.db.session() as session:
            series_list = list_library(session, root_path, series_id=series_id)
        result: list[dict[str, Any]] = []
        for series in series_list:
            for chapter in series.get("chapters", []):
                folder = chapter.get("folder_path")
                cdir = Path(folder) if folder else None
                selected = select_input(cdir) if cdir is not None else {
                    "stage": None,
                    "dir": None,
                    "files": [],
                    "raw_files": [],
                    "retouch_files": [],
                    "retouch_complete": False,
                }
                state = (chapter.get("stage_states") or {}).get("upscale")
                ops = chapter.get("operations") or {}
                upscale_applied = bool(
                    ops.get("upscale") or (state or {}).get("state") == "ready"
                )
                raw_stage = chapter.get("stages", {}).get("raw") or {}
                if not selected["files"] and not upscale_applied:
                    continue
                input_dir = selected["dir"]
                input_resolution = _first_image_size(input_dir)
                upscale_resolution = None
                if upscale_applied:
                    upscale_resolution = _first_image_size(cdir / "raw" if cdir is not None else None)
                result.append(
                    {
                        "chapter_id": chapter["chapter_id"],
                        "chapter_uid": chapter.get("uid"),
                        "series_id": chapter["series_id"],
                        "series_uid": series.get("uid"),
                        "series_title": series.get("name") or series.get("title_original") or "",
                        "title_original": series.get("title_original"),
                        "label": chapter.get("label") or "",
                        "number": chapter.get("number"),
                        "kind": chapter.get("kind"),
                        "folder_path": str(cdir) if cdir is not None else None,
                        "raw_pages": len(selected["raw_files"]),
                        "retouch_pages": len(selected["raw_files"]) if ops.get("retouch") else 0,
                        "retouch_complete": bool(ops.get("retouch")),
                        "retouch_applied": bool(ops.get("retouch")),
                        "upscale_applied": upscale_applied,
                        "input_stage": selected["stage"],
                        "input_pages": len(selected["files"]),
                        "input_dir": str(input_dir) if input_dir is not None else None,
                        "input_resolution": input_resolution,
                        "upscale_resolution": upscale_resolution,
                        "needs_upscale": bool(selected["files"]) and not upscale_applied,
                        "can_upscale": bool(selected["files"]),
                        "upscale": {
                            "path": str(cdir / "raw") if cdir is not None else None,
                            "exists": upscale_applied,
                            "present": upscale_applied,
                            "files": int(raw_stage.get("files") or 0) if upscale_applied else 0,
                            "bytes": int(raw_stage.get("bytes") or 0) if upscale_applied else 0,
                            "status": (state or {}).get("state") if upscale_applied else None,
                            "state": (state or {}).get("state"),
                        },
                        "stage_state": state,
                        "stale": (state or {}).get("state") == "stale",
                    }
                )
        return result

    def list_volumes(
        self,
        root: str | Path,
        *,
        series_id: int | None = None,
    ) -> list[dict[str, Any]]:
        root_path = Path(root).expanduser().resolve(strict=False)
        with self.db.session() as session:
            volumes = list_volumes(session, root_path, series_id=series_id)
        result: list[dict[str, Any]] = []
        for volume in volumes:
            folder = volume.get("folder_path")
            vdir = Path(folder) if folder else None
            selected = select_input(vdir) if vdir is not None else {
                "stage": None,
                "dir": None,
                "files": [],
                "raw_files": [],
                "retouch_files": [],
                "retouch_complete": False,
            }
            ops = volume.get("operations") or {}
            upscale_applied = bool(ops.get("upscale") or (volume.get("stages", {}).get("upscale") or {}).get("present"))
            raw_stage = volume.get("stages", {}).get("raw") or {}
            if not selected["files"] and not upscale_applied:
                continue
            input_dir = selected["dir"]
            result.append(
                {
                    "volume_id": volume["volume_id"],
                    "volume_uid": volume.get("uid"),
                    "series_id": volume["series_id"],
                    "series_uid": volume.get("series_uid"),
                    "series_title": volume.get("series_title") or "",
                    "label": volume.get("label") or "",
                    "number": volume.get("number"),
                    "folder_path": str(vdir) if vdir is not None else None,
                    "raw_pages": len(selected["raw_files"]),
                    "retouch_pages": len(selected["raw_files"]) if ops.get("retouch") else 0,
                    "retouch_complete": bool(ops.get("retouch")),
                    "retouch_applied": bool(ops.get("retouch")),
                    "upscale_applied": upscale_applied,
                    "input_stage": selected["stage"],
                    "input_pages": len(selected["files"]),
                    "input_dir": str(input_dir) if input_dir is not None else None,
                    "input_resolution": _first_image_size(input_dir),
                    "upscale_resolution": _first_image_size(vdir / "raw" if vdir is not None else None) if upscale_applied else None,
                    "needs_upscale": bool(selected["files"]) and not upscale_applied,
                    "can_upscale": bool(selected["files"]),
                    "upscale": {
                        "path": str(vdir / "raw") if vdir is not None else None,
                        "exists": upscale_applied,
                        "present": upscale_applied,
                        "files": int(raw_stage.get("files") or 0) if upscale_applied else 0,
                        "bytes": int(raw_stage.get("bytes") or 0) if upscale_applied else 0,
                    },
                }
            )
        return result

    # ------------------------------------------------------------------ targeted info
    def get_chapter_info(self, root: str | Path, chapter_id: int) -> dict[str, Any] | None:
        root_path = Path(root).expanduser().resolve(strict=False)
        with self.db.session() as session:
            chapter = session.get(Chapter, chapter_id)
            if chapter is None:
                return None
            series_id = int(chapter.series_id)
        for item in self.list_chapters(root_path, series_id=series_id):
            if int(item["chapter_id"]) == int(chapter_id):
                return item
        return None

    def get_volume_info(self, root: str | Path, volume_id: int) -> dict[str, Any] | None:
        root_path = Path(root).expanduser().resolve(strict=False)
        with self.db.session() as session:
            volume = session.get(Volume, volume_id)
            if volume is None:
                return None
            series_id = int(volume.series_id)
        for item in self.list_volumes(root_path, series_id=series_id):
            if int(item["volume_id"]) == int(volume_id):
                return item
        return None

    # ------------------------------------------------------------------ job control
    def start_chapter(
        self,
        chapter_id: int,
        root: str | Path | None = None,
        *,
        exe: str | Path | None = None,
        folder_path: str | Path | None = None,
    ) -> dict[str, Any]:
        return self._start_target(
            "chapter", chapter_id, root, exe=exe, folder_path=folder_path
        )

    def start_volume(
        self,
        volume_id: int,
        root: str | Path | None = None,
        *,
        exe: str | Path | None = None,
    ) -> dict[str, Any]:
        return self._start_target("volume", volume_id, root, exe=exe)

    def start_missing_chapters(self, root: str | Path | None = None) -> dict[str, Any]:
        """Поставить в очередь все главы, у которых ещё нет результата апскейла."""
        if root is None:
            with self.db.session() as session:
                root_path = resolve_library_root(session, self.config)
        else:
            root_path = Path(root).expanduser().resolve(strict=False)
        items = self.list_chapters(root_path)
        enqueued: list[dict[str, Any]] = []
        skipped: list[dict[str, Any]] = []
        for item in items:
            if not (item.get("can_upscale") and item.get("needs_upscale")):
                continue
            if (item.get("upscale") or {}).get("present"):
                continue
            chapter_id = int(item["chapter_id"])
            try:
                enqueued.append(
                    self.start_chapter(
                        chapter_id, root_path, folder_path=item.get("folder_path")
                    )
                )
            except UpscalerError as exc:
                skipped.append({"chapter_id": chapter_id, "error": exc.detail})
            except Exception as exc:  # noqa: BLE001
                skipped.append({"chapter_id": chapter_id, "error": str(exc)})
        return {
            "enqueued": enqueued,
            "skipped": skipped,
            "queue": self.queued(),
        }

    def _start_target(
        self,
        target_type: str,
        target_id: int,
        root: str | Path | None,
        *,
        exe: str | Path | None = None,
        folder_path: str | Path | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            existing = self._active_or_queued_for_target_locked(target_type, target_id)
            if existing is not None:
                state_label = "выполняется" if existing.status == "running" else "уже в очереди"
                raise UpscalerConflictError(
                    f"Апскейл «{existing.series_title} · {existing.chapter_label}» "
                    f"{state_label} ({existing.id})."
                )

            backend = self._probe(exe)
            if not backend.get("available"):
                raise UpscalerError(backend.get("error") or "Бэкенд MangaJaNai недоступен")
            exe_path = Path(backend["path"])
            model_dirs = [Path(item) for item in backend.get("model_dirs") or []]

            if root is None:
                with self.db.session() as session:
                    root_path = resolve_library_root(session, self.config)
            else:
                root_path = Path(root).expanduser().resolve(strict=False)

            volume_id: int | None = None
            chapter_id_for_job = 0
            with self.db.session() as session:
                if target_type == "volume":
                    volume = session.get(Volume, target_id)
                    if volume is None:
                        raise UpscalerNotFoundError("Том не найден")
                    series = session.get(Series, volume.series_id)
                    series_id = int(series.id) if series is not None else int(volume.series_id)
                    series_title = (
                        (series.title_ru or series.title_original)
                        if series is not None
                        else f"Серия {volume.series_id}"
                    )
                    chapter_label = volume.label
                    if not volume.uid:
                        ensure_uid(session, volume)
                    chapter_uid = volume.uid or ""
                    cdir = ensure_volume_dir(session, root_path, volume, series=series, create=False)
                    if not cdir.is_dir():
                        raise UpscalerError("У тома ещё нет папки со страницами raw.")
                    _compact_legacy_sources(session, cdir, volume.uid, volume)
                    volume_id = volume.id
                else:
                    chapter = session.get(Chapter, target_id)
                    if chapter is None:
                        raise UpscalerNotFoundError("Глава не найдена")
                    series = session.get(Series, chapter.series_id)
                    series_id = int(series.id) if series is not None else int(chapter.series_id)
                    series_title = (
                        (series.title_ru or series.title_original)
                        if series is not None
                        else f"Серия {chapter.series_id}"
                    )
                    chapter_label = chapter.label
                    if not chapter.uid:
                        ensure_uid(session, chapter)
                    chapter_uid = chapter.uid or ""
                    if folder_path:
                        cdir_candidate = ensure_within_root(Path(folder_path), root_path)
                        cdir = cdir_candidate if cdir_candidate.is_dir() else None
                    else:
                        index = scan_library(root_path)
                        cdir = chapter_dir_existing(root_path, chapter, index, session=session)
                    if cdir is None:
                        raise UpscalerError(
                            "У главы ещё нет папки с исходными страницами в библиотеке (raw)."
                        )
                    _compact_legacy_sources(session, cdir, chapter.uid, chapter)
                    chapter_id_for_job = target_id

            selected = select_input(cdir)
            if not selected["files"] or selected["stage"] is None:
                entity = "тома" if target_type == "volume" else "главы"
                raise UpscalerError(
                    f"У {entity} нет страниц raw для апскейла. "
                    "Сначала скачайте/прикрепите исходники."
                )
            input_files: list[Path] = list(selected["files"])
            # Проверяем конфликт имён до создания временной папки и задачи.
            expected_output_names(input_files)

            tmp_base = ensure_tmp_dir(root_path)
            tmp_dir: Path | None = None
            job_id = ""
            while True:
                self._counter += 1
                candidate_id = f"job-{self._counter}"
                candidate_dir = tmp_base / candidate_id
                if candidate_id not in self._jobs and not candidate_dir.exists():
                    job_id = candidate_id
                    tmp_dir = candidate_dir
                    break
            assert tmp_dir is not None

            log_dir = Path(self.config.base_dir) / "logs" / "upscaler"
            try:
                log_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
            log_file = log_dir / f"{job_id}.log"
            target_dir = ensure_within_root(cdir / "raw", root_path)
            source_fingerprint = fingerprint_files(input_files, tag=str(selected["stage"]))
            input_resolution = _first_image_size(selected["dir"])

            job = UpscaleJob(
                id=job_id,
                chapter_id=chapter_id_for_job,
                chapter_uid=chapter_uid,
                chapter_label=chapter_label,
                series_id=series_id,
                series_title=series_title,
                library_root=str(root_path),
                chapter_dir=str(cdir),
                input_stage=str(selected["stage"]),
                input_dir=str(selected["dir"]),
                input_files=[str(p) for p in input_files],
                input_resolution=input_resolution,
                total=len(input_files),
                output_dir=str(target_dir),
                tmp_dir=str(tmp_dir),
                log_file=str(log_file),
                exe_path=str(exe_path),
                model_dirs=[str(p) for p in model_dirs],
                source_fingerprint=source_fingerprint,
                target_type=target_type,
                volume_id=volume_id,
                status="queued",
                started_at=None,
            )
            self._jobs[job_id] = job
            if self._active_job() is None:
                self._launch_locked(job)
            else:
                self._queue.append(job_id)
                self._persist_state(job, "queued", self._details(job, state="queued"))
            return job.snapshot()

    def _launch_locked(self, job: UpscaleJob, root_path: Path | None = None) -> None:
        """Запустить подготовленную задачу (вызывается под self._lock)."""
        root = Path(root_path) if root_path is not None else Path(job.library_root)
        tmp_dir = Path(job.tmp_dir)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        with job._lock:
            job.status = "running"
            job.started_at = time.time()
            job.finished_at = None
            job.error = None
        self._active_id = job.id
        self._last_id = job.id
        self._persist_state(job, "running", self._details(job, state="running"))
        try:
            self._write_log_header(job)
        except OSError:
            logger.warning("Не удалось открыть лог апскейла: %s", job.log_file)
        thread = threading.Thread(
            target=self._run,
            args=(job, root),
            name=f"upscale-{job.id}",
            daemon=True,
        )
        job.thread = thread
        thread.start()

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                raise UpscalerNotFoundError("Задача апскейла не найдена")
            return job.snapshot()

    def current(self) -> dict[str, Any] | None:
        with self._lock:
            job = self._active_job() or (self._jobs.get(self._last_id) if self._last_id else None)
            return job.snapshot() if job is not None else None

    def active(self) -> dict[str, Any] | None:
        with self._lock:
            job = self._active_job()
            return job.snapshot() if job is not None else None

    def queued(self) -> list[dict[str, Any]]:
        with self._lock:
            result: list[dict[str, Any]] = []
            for job_id in list(self._queue):
                job = self._jobs.get(job_id)
                if job is None:
                    continue
                snapshot = job.snapshot()
                if snapshot.get("status") == "queued":
                    result.append(snapshot)
            return result

    def _active_or_queued_for_target_locked(
        self, target_type: str, target_id: int
    ) -> UpscaleJob | None:
        candidates: list[UpscaleJob] = []
        active = self._active_job()
        if active is not None:
            candidates.append(active)
        for job_id in list(self._queue):
            job = self._jobs.get(job_id)
            if job is not None:
                candidates.append(job)
        for job in candidates:
            with job._lock:
                if job.status not in ACTIVE_STATUSES:
                    continue
            if job.target_type != target_type:
                continue
            if target_type == "volume":
                if job.volume_id is not None and int(job.volume_id) == int(target_id):
                    return job
            elif int(job.chapter_id) == int(target_id):
                return job
        return None

    def has_active_chapter(self, chapter_id: int) -> bool:
        with self._lock:
            return self._active_or_queued_for_target_locked("chapter", chapter_id) is not None

    def has_active_volume(self, volume_id: int) -> bool:
        with self._lock:
            return self._active_or_queued_for_target_locked("volume", volume_id) is not None

    def cancel(self, job_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            if job_id:
                job = self._jobs.get(job_id)
                if job is None:
                    raise UpscalerNotFoundError("Задача апскейла не найдена")
            else:
                job = self._active_job()
                if job is None:
                    last = self._jobs.get(self._last_id) if self._last_id else None
                    if last is None:
                        raise UpscalerNotFoundError("Нет задач апскейла")
                    return last.snapshot()
            with job._lock:
                if job.status not in ACTIVE_STATUSES:
                    return job.snapshot()
                if job.status == "queued":
                    queued_cancel = True
                else:
                    queued_cancel = False
                    job.cancel_requested = True
                    job.cancel_event.set()
                    if job.status == "running":
                        job.status = "cancelling"
                    proc = job.process
            if queued_cancel:
                try:
                    self._queue.remove(job.id)
                except ValueError:
                    pass
                with job._lock:
                    job.cancel_requested = True
                    job.cancel_event.set()
                    job.status = "cancelled"
                    job.finished_at = job.finished_at or time.time()
                    job.current_file = None
                _rmtree(Path(job.tmp_dir))
                _rmtree(tmp_root(Path(job.library_root)) / f"{job.id}-backup")
                self._persist_state(job, "cancelled", self._details(job, state="cancelled"))
                return job.snapshot()
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
            return job.snapshot()

    def cancel_queue(self) -> dict[str, Any]:
        with self._lock:
            job_ids = list(self._queue)
            self._queue.clear()
            cancelled: list[dict[str, Any]] = []
            for job_id in job_ids:
                job = self._jobs.get(job_id)
                if job is None:
                    continue
                with job._lock:
                    if job.status != "queued":
                        continue
                    job.cancel_requested = True
                    job.cancel_event.set()
                    job.status = "cancelled"
                    job.finished_at = job.finished_at or time.time()
                    job.current_file = None
                _rmtree(Path(job.tmp_dir))
                _rmtree(tmp_root(Path(job.library_root)) / f"{job.id}-backup")
                self._persist_state(job, "cancelled", self._details(job, state="cancelled"))
                cancelled.append(job.snapshot())
            return {"cancelled": len(cancelled), "jobs": cancelled}

    def cancel_active(self) -> dict[str, Any]:
        with self._lock:
            job = self._active_job()
        if job is None:
            return {"cancelled": False, "job": None}
        return {"cancelled": True, "job": self.cancel(job.id)}

    def shutdown(self) -> None:
        try:
            self.cancel_queue()
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            job = self._active_job()
        if job is not None:
            try:
                self.cancel(job.id)
            except Exception:  # noqa: BLE001
                pass
            thread = job.thread
            if thread is not None and thread.is_alive():
                thread.join(timeout=8.0)
            with job._lock:
                proc = job.process
            if proc is not None and proc.poll() is None:
                try:
                    proc.kill()
                except OSError:
                    pass

    def _active_job(self) -> UpscaleJob | None:
        if not self._active_id:
            return None
        job = self._jobs.get(self._active_id)
        if job is None:
            return None
        with job._lock:
            if job.status in ACTIVE_STATUSES:
                return job
        return None

    # ------------------------------------------------------------------ state helpers
    def _details(self, job: UpscaleJob, *, state: str | None = None, error: str | None = None) -> dict[str, Any]:
        with job._lock:
            completed = job.completed
            total = job.total
            current = job.current_file
            duration = None
            if job.started_at is not None:
                end = job.finished_at if job.finished_at is not None else time.time()
                duration = round(max(0.0, end - job.started_at), 2)
            details: dict[str, Any] = {
                "job_id": job.id,
                "input_stage": job.input_stage,
                "total_pages": total,
                "completed_pages": completed,
                "progress_percent": round((completed / total) * 100.0, 1) if total else 0.0,
                "preset": DEFAULT_PRESET,
                "format": DEFAULT_FORMAT,
                "scale": DEFAULT_SCALE,
                "profile": job.profile.get("label") or "MangaJaNai",
                "output_dir": job.output_dir,
                "input_resolution": job.input_resolution,
                "output_resolution": (
                    _first_image_size(Path(job.output_dir))
                    if state in (None, "ready")
                    else None
                ),
            }
            if current and state in (None, "running"):
                details["current_file"] = current
            if error or job.error:
                details["error"] = (error or job.error or "")[:2000]
            if duration is not None:
                details["duration_sec"] = duration
            if job.cancel_requested and state == "cancelled":
                details["cancelled"] = True
            if job.log_file:
                details["log_file"] = job.log_file
            return details

    def _persist_state(self, job: UpscaleJob, state: str, details: dict[str, Any]) -> None:
        try:
            with self.db.session() as session:
                set_stage_state(
                    session,
                    job.chapter_uid,
                    "upscale",
                    state,
                    source_fingerprint=job.source_fingerprint,
                    details=details,
                )
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось сохранить stage_state upscale для главы %s", job.chapter_id)

    def _after_source_replaced(self, job: UpscaleJob, root: Path) -> None:
        """После замены raw обновить ссылки страниц перевода и поля трекера."""
        cdir = Path(job.chapter_dir)
        try:
            with self.db.session() as session:
                if job.target_type == "chapter" and job.chapter_id:
                    chapter = session.get(Chapter, job.chapter_id)
                    if chapter is not None:
                        raw_files = _source_images(cdir / "raw")
                        chapter.raw_path = str(cdir / "raw")
                        chapter.raw_status = "ready"
                        chapter.raw_pages = len(raw_files)
                        chapter.downloaded = True
                        if chapter.downloaded_at is None:
                            from datetime import date

                            chapter.downloaded_at = date.today()
                        try:
                            from scanlate.library.links import _rebind_translation_pages_to_best_source

                            _rebind_translation_pages_to_best_source(session, chapter, cdir)
                        except Exception:  # noqa: BLE001
                            pass
                        set_sidecar_operation(cdir, "upscale", True, root=root)
                else:
                    set_sidecar_operation(cdir, "upscale", True, root=root)
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось обновить ссылки после апскейла %s", cdir)

    def _refresh_sidecar(self, job: UpscaleJob) -> None:
        try:
            with self.db.session() as session:
                if job.target_type == "volume" and job.volume_id is not None:
                    volume = session.get(Volume, job.volume_id)
                    if volume is None:
                        refresh_volume_sidecar(Path(job.chapter_dir), root=job.library_root)
                        return
                    series = session.get(Series, volume.series_id)
                    refresh_volume_sidecar(
                        Path(job.chapter_dir),
                        root=job.library_root,
                        session=session,
                        volume=volume,
                        series=series,
                        create=False,
                    )
                    return
                chapter = session.get(Chapter, job.chapter_id)
                if chapter is None:
                    refresh_chapter_sidecar(Path(job.chapter_dir), root=job.library_root)
                    return
                series = session.get(Series, chapter.series_id)
                refresh_chapter_sidecar(
                    Path(job.chapter_dir),
                    root=job.library_root,
                    session=session,
                    chapter=chapter,
                    series=series,
                )
        except Exception:  # noqa: BLE001
            logger.exception("Не удалось обновить sidecar после апскейла %s", job.chapter_dir)

    def _append_log(self, job: UpscaleJob, text: str) -> None:
        try:
            with open(job.log_file, "a", encoding="utf-8") as fh:
                fh.write(text)
                if not text.endswith("\n"):
                    fh.write("\n")
        except OSError:
            pass

    def _write_log_header(self, job: UpscaleJob) -> None:
        command = build_command(
            job.exe_path,
            job.input_files,
            job.tmp_dir,
            model_dirs=job.model_dirs,
        )
        lines = [
            f"[{_iso(time.time())}] upscale job={job.id} chapter={job.chapter_id} ({job.series_title} · {job.chapter_label})",
            f"input_stage={job.input_stage} input_dir={job.input_dir} pages={job.total}",
            f"profile={job.profile.get('label')} flags={' '.join(job.profile.get('flags') or [])}",
            "command=" + subprocess.list2cmdline(command),
            "",
        ]
        with open(job.log_file, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")

    # ------------------------------------------------------------------ worker
    def _run(self, job: UpscaleJob, root: Path) -> None:
        tmp_dir = Path(job.tmp_dir)
        backup_dir = tmp_root(root) / f"{job.id}-backup"
        try:
            # Ждём освобождения общего GPU-lock, но умеем отменить ожидание.
            acquired = False
            while not job.cancel_event.is_set():
                if GPU_LOCK.acquire(timeout=0.2):
                    acquired = True
                    break
            if job.cancel_event.is_set():
                if acquired:
                    GPU_LOCK.release()
                self._mark_cancelled(job, tmp_dir, backup_dir)
                return
            try:
                self._run_locked(job, root, tmp_dir, backup_dir)
            finally:
                GPU_LOCK.release()
        except Exception as exc:  # noqa: BLE001
            logger.exception("Задача апскейла %s завершилась ошибкой", job.id)
            self._mark_failed(
                job,
                f"{type(exc).__name__}: {exc}" if not isinstance(exc, UpscalerError) else exc.detail,
                tmp_dir,
                backup_dir,
            )
        finally:
            with job._lock:
                job.process = None
            self._finish(job)

    def _run_locked(self, job: UpscaleJob, root: Path, tmp_dir: Path, backup_dir: Path) -> None:
        model_dirs = [Path(item) for item in job.model_dirs if Path(item).is_dir()]
        command = build_command(job.exe_path, job.input_files, tmp_dir, model_dirs=model_dirs)
        child_env = os.environ.copy()
        # На Windows-локалях без кириллицы (например, cp1252 на CI/зарубежных
        # машинах) Python-бэкенд/скрипты падают при печати кириллических путей.
        child_env["PYTHONIOENCODING"] = "utf-8"
        child_env["PYTHONUTF8"] = "1"
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
            "env": child_env,
        }
        try:
            popen_kwargs["cwd"] = str(Path(job.exe_path).parent)
        except OSError:
            pass
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        proc = subprocess.Popen(command, **popen_kwargs)
        with job._lock:
            job.process = proc

        stats_lock = threading.Lock()
        stats: dict[str, Any] = {
            "progress_events": 0,
            "saved": set(),
            "errors": [],
            "current_file": None,
            "lines": deque(maxlen=20),
        }

        def reader() -> None:
            try:
                if proc.stdout is None:
                    return
                for raw_line in proc.stdout:
                    line = raw_line.rstrip("\r\n")
                    if not line:
                        continue
                    self._append_log(job, line)
                    with stats_lock:
                        stats["lines"].append(line)
                        lowered = line.strip()
                        if lowered.startswith("PROGRESS="):
                            stats["progress_events"] += 1
                        elif lowered.lower().startswith("error"):
                            stats["errors"].append(lowered)
                        elif lowered.lower().startswith("save image:"):
                            stats["saved"].add(lowered.split(":", 1)[1].strip())
                        match = _INPUT_LINE_RE.match(line.strip())
                        if match:
                            stats["current_file"] = Path(match.group(1)).name
            except Exception:  # noqa: BLE001
                logger.exception("Ошибка чтения вывода апскейлера %s", job.id)

        reader_thread = threading.Thread(target=reader, name=f"upscale-log-{job.id}", daemon=True)
        reader_thread.start()

        last_persist = 0.0
        cancel_deadline: float | None = None
        while proc.poll() is None:
            if job.cancel_event.is_set():
                if cancel_deadline is None:
                    cancel_deadline = time.time() + 3.0
                    try:
                        proc.terminate()
                    except OSError:
                        pass
                elif time.time() >= cancel_deadline:
                    try:
                        proc.kill()
                    except OSError:
                        pass
            outputs = list_images(tmp_dir)
            with stats_lock:
                progress_events = int(stats["progress_events"])
                saved_count = len(stats["saved"])
                current_from_line = stats["current_file"]
            completed = min(job.total, max(progress_events, saved_count, len(outputs)))
            current = current_from_line
            if completed < job.total and not current:
                current = Path(job.input_files[min(completed, job.total - 1)]).name
            changed = False
            with job._lock:
                if job.completed != completed or job.current_file != current:
                    job.completed = completed
                    job.current_file = current
                    changed = True
            now = time.time()
            if changed or (now - last_persist) >= 1.0:
                last_persist = now
                if not job.cancel_requested:
                    self._persist_state(job, "running", self._details(job))
            time.sleep(0.2)

        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except OSError:
                pass
            proc.wait(timeout=3.0)
        reader_thread.join(timeout=3.0)
        with job._lock:
            job.process = None

        if job.cancel_requested or job.cancel_event.is_set():
            self._mark_cancelled(job, tmp_dir, backup_dir)
            return

        with stats_lock:
            progress_events = int(stats["progress_events"])
            errors = list(stats["errors"])
            tail_lines = list(stats["lines"])[-5:]
        completed = min(job.total, max(progress_events, len(list_images(tmp_dir))))
        with job._lock:
            job.completed = completed
            job.current_file = None

        if proc.returncode != 0 or errors:
            if errors:
                message = errors[-1]
            elif tail_lines:
                message = f"mangajanai_upscale завершился с кодом {proc.returncode}: {tail_lines[-1]}"
            else:
                message = f"mangajanai_upscale завершился с кодом {proc.returncode}"
            self._mark_failed(job, message, tmp_dir, backup_dir)
            return

        expected = expected_output_names([Path(item) for item in job.input_files])
        output_images = list_images(tmp_dir)
        output_names = {p.name.casefold(): p for p in output_images}
        missing = [name for name in expected if name.casefold() not in output_names]
        if missing:
            message = (
                f"MangaJaNai не создал все страницы: отсутствует {len(missing)} из {len(expected)} "
                f"(например, {missing[0]})"
            )
            self._mark_failed(job, message, tmp_dir, backup_dir)
            return

        # Сохраняем цвет/RGBA у цветных страниц и 8-битный L у серых.
        preserve_output_channel_layouts(job.input_files, tmp_dir)

        # Атомарная замена исходников: .tmp/job-N -> <chapter>/raw.
        target_dir = ensure_within_root(Path(job.output_dir), root)
        try:
            install_upscale_dir(tmp_dir, target_dir, backup_dir)
        except Exception as exc:  # noqa: BLE001
            self._mark_failed(job, f"Не удалось заменить raw результатом апскейла: {exc}", tmp_dir, backup_dir)
            return

        with job._lock:
            job.completed = job.total
            job.current_file = None
            job.finished_at = time.time()
            job.error = None
        self._append_log(job, f"[{_iso(job.finished_at)}] done: {job.total} pages -> {target_dir}")
        try:
            self._persist_state(job, "ready", self._details(job))
            self._after_source_replaced(job, root)
            self._refresh_sidecar(job)
            # Сообщаем UI о готовности сразу после замены raw и sidecar:
            # подключение к переводу может быть заметно медленнее.
            with job._lock:
                job.status = "done"
            self._auto_link_translation(job, root)
        finally:
            _rmtree(tmp_dir)
            _rmtree(backup_dir)

    def _auto_link_translation(self, job: UpscaleJob, root: Path) -> None:
        """Отдельная операция после успешного апскейла: подключить главу к переводу."""
        if job.target_type != "chapter" or not job.chapter_id:
            return
        try:
            from scanlate.library import connect_chapter_to_translation

            with self.db.session() as session:
                result = connect_chapter_to_translation(
                    session,
                    root,
                    int(job.chapter_id),
                    mode="after_upscale",
                    chapter_dir=job.chapter_dir,
                )
            if result.get("created"):
                self._append_log(
                    job,
                    f"[{_iso(time.time())}] translation link created: "
                    f"title={result.get('translator_title_id')} chapter={result.get('translator_chapter_id')}",
                )
        except Exception as exc:  # noqa: BLE001 - связь не должна отменять готовый апскейл
            logger.warning(
                "Не удалось автоматически подключить главу %s к переводу после апскейла: %s",
                job.chapter_id,
                exc,
            )
            self._append_log(job, f"[{_iso(time.time())}] translation link warning: {exc}")

    def _mark_failed(self, job: UpscaleJob, message: str, tmp_dir: Path, backup_dir: Path) -> None:
        message = (message or "Ошибка апскейла").strip()
        logger.error("Апскейл %s (%s) не удался: %s", job.id, job.chapter_label, message)
        self._append_log(job, f"[{_iso(time.time())}] error: {message}")
        # Сначала убираем временные файлы, и только потом помечаем задачу
        # завершённой — чтобы клиент, увидев status=error, уже не застал .tmp/job-N.
        _rmtree(tmp_dir)
        _rmtree(backup_dir)
        with job._lock:
            job.status = "error"
            job.error = message[:2000]
            job.finished_at = job.finished_at or time.time()
            job.current_file = None
        self._persist_state(job, "failed", self._details(job, error=message))

    def _mark_cancelled(self, job: UpscaleJob, tmp_dir: Path, backup_dir: Path) -> None:
        self._append_log(job, f"[{_iso(time.time())}] cancelled")
        _rmtree(tmp_dir)
        _rmtree(backup_dir)
        with job._lock:
            job.status = "cancelled"
            job.finished_at = job.finished_at or time.time()
            job.current_file = None
        self._persist_state(job, "cancelled", self._details(job, state="cancelled"))

    def _finish(self, job: UpscaleJob) -> None:
        with self._lock:
            if self._active_id == job.id:
                self._active_id = None
            while True:
                next_job: UpscaleJob | None = None
                while self._queue:
                    candidate_id = self._queue.popleft()
                    candidate = self._jobs.get(candidate_id)
                    if candidate is None:
                        continue
                    with candidate._lock:
                        if candidate.status != "queued":
                            continue
                    next_job = candidate
                    break
                if next_job is None:
                    return
                try:
                    self._launch_locked(next_job, Path(next_job.library_root))
                    return
                except Exception as exc:  # noqa: BLE001
                    logger.exception("Не удалось запустить задачу апскейла из очереди %s", next_job.id)
                    self._mark_failed(
                        next_job,
                        f"{type(exc).__name__}: {exc}",
                        Path(next_job.tmp_dir),
                        tmp_root(Path(next_job.library_root)) / f"{next_job.id}-backup",
                    )


__all__ = ["ACTIVE_STATUSES", "UpscaleJob", "UpscalerState"]
