from __future__ import annotations

import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from PIL import Image

from .engine import EngineError, InpaintEngine
from .projects import ProjectError, ProjectStore

logger = logging.getLogger("cleanlist.jobs")

ACTIVE_STATUSES = {"queued", "running", "cancelling"}


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds")


@dataclass
class Job:
    id: str
    project_id: str
    project_name: str
    scope: str
    indices: list[int]
    total: int
    mask_hash: str
    settings: dict[str, int]
    strokes: list[dict[str, Any]]
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    current_index: int | None = None
    current_file: str | None = None
    completed: int = 0
    succeeded: int = 0
    failed: int = 0
    failures: list[dict[str, Any]] = field(default_factory=list)
    done_indices: list[int] = field(default_factory=list)
    error: str | None = None
    cancel_requested: bool = False
    cancel_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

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
            return {
                "id": self.id,
                "project_id": self.project_id,
                "project_name": self.project_name,
                "scope": self.scope,
                "indices": list(self.indices),
                "status": self.status,
                "total": self.total,
                "completed": self.completed,
                "succeeded": self.succeeded,
                "failed": self.failed,
                "failures": list(self.failures[-20:]),
                "done_indices": list(self.done_indices),
                "current_index": self.current_index,
                "current_file": self.current_file,
                "progress": round(self.completed / self.total, 4) if self.total else 0.0,
                "started_at": _iso(self.started_at),
                "finished_at": _iso(self.finished_at),
                "elapsed_sec": round(elapsed, 2),
                "eta_sec": round(eta, 1) if eta is not None else None,
                "error": self.error,
                "cancel_requested": self.cancel_requested,
                "active": self.status in ACTIVE_STATUSES,
            }


class JobManager:
    def __init__(self, store: ProjectStore, engine: InpaintEngine) -> None:
        self.store = store
        self.engine = engine
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._active_id: str | None = None
        self._last_id: str | None = None

    # ------------------------------------------------------------------ public API
    def start(self, pid: str, scope: str = "all", page_index: int | None = None) -> dict[str, Any]:
        if scope not in ("all", "page"):
            raise ProjectError("Неизвестный тип задачи.")
        if self.engine.status != "ready":
            raise EngineError(self.engine.error or "Модель ещё не готова. Попробуйте через несколько секунд.")
        try:
            project = self.store.resolve(pid)
        except KeyError as exc:
            raise ProjectError("Проект не найден.") from exc
        files = project["files"]
        if not files:
            raise ProjectError("В проекте нет страниц для обработки.")
        if scope == "page":
            if page_index is None or page_index < 0 or page_index >= len(files):
                raise ProjectError("Страница для обработки не найдена.")
            indices = [int(page_index)]
        else:
            indices = list(range(len(files)))
        mask = self.store.get_mask(pid)
        if not mask["exists"] or not mask["mask_hash"]:
            raise ProjectError("Сначала выделите водяной знак кистью — маска пуста.")
        with self._lock:
            if self._active_id:
                active = self._jobs.get(self._active_id)
                if active and active.status in ACTIVE_STATUSES:
                    raise ProjectError("Обработка уже идёт. Дождитесь окончания или остановите текущую задачу.")
            job_id = uuid.uuid4().hex[:10]
            job = Job(
                id=job_id,
                project_id=pid,
                project_name=project["name"],
                scope=scope,
                indices=indices,
                total=len(indices),
                mask_hash=mask["mask_hash"],
                settings=dict(mask["settings"]),
                strokes=mask["strokes"],
            )
            self._jobs[job_id] = job
            self._active_id = job_id
            self._last_id = job_id
            thread = threading.Thread(target=self._run, args=(job,), name=f"clean-job-{job_id}", daemon=True)
            job.thread = thread
            thread.start()
        return job.snapshot()

    def get(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                raise ProjectError("Задача не найдена.")
            return job.snapshot()

    def current(self) -> dict[str, Any] | None:
        with self._lock:
            job_id = self._active_id or self._last_id
            job = self._jobs.get(job_id) if job_id else None
            return job.snapshot() if job else None

    def active(self) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(self._active_id) if self._active_id else None
            if job and job.status in ACTIVE_STATUSES:
                return job.snapshot()
            return None

    def cancel(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = self._jobs.get(job_id)
        if not job:
            raise ProjectError("Задача не найдена.")
        with job._lock:
            was_active = job.status in ACTIVE_STATUSES
            if was_active:
                job.cancel_requested = True
                job.cancel_event.set()
                if job.status in ("running", "queued"):
                    job.status = "cancelling"
        return job.snapshot()

    def shutdown(self) -> None:
        with self._lock:
            job = self._jobs.get(self._active_id) if self._active_id else None
        if job:
            job.cancel_event.set()
            if job.thread:
                job.thread.join(timeout=8.0)

    # ------------------------------------------------------------------ worker
    def _run(self, job: Job) -> None:
        with job._lock:
            cancelled_early = job.cancel_event.is_set()
            if cancelled_early:
                job.status = "cancelled"
                job.finished_at = time.time()
            else:
                job.status = "running"
                job.started_at = time.time()
        if cancelled_early:
            self._finish(job)
            return
        try:
            project = self.store.resolve(job.project_id)
            ref_width = project["ref_width"]
            for index in job.indices:
                if job.cancel_event.is_set():
                    break
                source, project = self.store.source_file(job.project_id, index)
                with job._lock:
                    job.current_index = index
                    job.current_file = source.name
                page_started = time.perf_counter()
                try:
                    with Image.open(source) as opened:
                        image = opened.convert("RGB")
                    mask = self.store.rasterize_mask(
                        job.strokes,
                        job.settings,
                        image.width,
                        image.height,
                        ref_width,
                        apply_dilation=True,
                    )
                    context_px = max(8, int(round(job.settings["context"] * image.width / max(1, ref_width))))
                    result = self.engine.inpaint(
                        image,
                        mask,
                        context_px=context_px,
                        max_side=job.settings["max_side"],
                    )
                    self.store.save_result_image(
                        job.project_id, project, index, result, job.settings, job.mask_hash
                    )
                    ok = True
                    error_message = None
                except Exception as exc:  # keep processing the rest of the chapter
                    ok = False
                    error_message = str(exc) if isinstance(exc, EngineError) else f"Ошибка обработки страницы: {exc}"
                    logger.exception("Failed to process %s page %s", job.project_id, source.name)
                page_elapsed = time.perf_counter() - page_started
                with job._lock:
                    job.completed += 1
                    job.done_indices.append(index)
                    if ok:
                        job.succeeded += 1
                    else:
                        job.failed += 1
                        job.failures.append(
                            {"index": index, "filename": source.name, "error": error_message, "seconds": round(page_elapsed, 2)}
                        )
            with job._lock:
                job.finished_at = time.time()
                job.current_index = None
                job.current_file = None
                if job.cancel_requested:
                    job.status = "cancelled"
                elif job.succeeded == 0 and job.failed > 0:
                    job.status = "error"
                    job.error = job.failures[-1]["error"] if job.failures else "Не удалось обработать страницы."
                else:
                    job.status = "done"
                    if job.failed:
                        job.error = f"Не удалось обработать страниц: {job.failed}."
        except Exception as exc:  # infrastructure failure, e.g. project vanished
            logger.exception("Job %s crashed", job.id)
            with job._lock:
                job.finished_at = time.time()
                job.status = "error"
                job.error = f"Задача прервана: {exc}"
                job.current_index = None
                job.current_file = None
        finally:
            self._finish(job)

    def _finish(self, job: Job) -> None:
        with self._lock:
            if self._active_id == job.id:
                self._active_id = None
