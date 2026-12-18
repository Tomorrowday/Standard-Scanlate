from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..config import Config
from .config import CleanConfig
from .engine import EngineError, InpaintEngine
from .jobs import JobManager
from .projects import ProjectError, ProjectStore

T = TypeVar("T")

PREFIX = "/api/clean"


class StrokePayload(BaseModel):
    points: list[list[float]] = Field(default_factory=list)
    width: float = 0.03
    erase: bool = False


class MaskPayload(BaseModel):
    strokes: list[StrokePayload] = Field(default_factory=list)
    settings: dict[str, Any] = Field(default_factory=dict)


class JobPayload(BaseModel):
    scope: Literal["all", "page"] = "all"
    page_index: int | None = None


class CleanlistState:
    """Общее состояние студии ретуши на время жизни FastAPI-приложения."""

    def __init__(self, config: Config) -> None:
        self._app_config = config
        self.config: CleanConfig = CleanConfig.from_app_config(config)
        self.config.ensure_dirs()
        self.store = ProjectStore(self.config)
        self.engine = InpaintEngine(self.config.model_dir)
        self.jobs = JobManager(self.store, self.engine)

    def set_library_root(self, root: str | Path) -> None:
        target = Path(root).expanduser().resolve()
        if self.config.library_root and self.config.library_root.resolve() == target:
            return
        active = self.jobs.active()
        if active:
            return
        self.config = CleanConfig.from_app_config(self._app_config, target)
        self.config.ensure_dirs()
        self.store = ProjectStore(self.config)
        self.jobs.store = self.store

    def ensure_loaded(self) -> None:
        """Ленивая загрузка весов: запускается при первом открытии студии."""
        self.engine.start_background_load()

    def shutdown(self) -> None:
        self.jobs.shutdown()


def _state(request: Request) -> CleanlistState:
    return request.app.state.cleanlist


def _guard(request: Request, fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    state = _state(request)
    try:
        return fn(*args, **kwargs)
    except ProjectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except EngineError as exc:
        status = 503 if state.engine.status != "ready" else 500
        raise HTTPException(status_code=status, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=404,
            detail="Проект не найден. Обновите список проектов.",
        ) from exc
    except IndexError as exc:
        raise HTTPException(status_code=404, detail="Страница не найдена.") from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Файл ещё не готов или был удалён.",
        ) from exc


router = APIRouter(prefix=PREFIX, tags=["cleanlist"])


# ---------------------------------------------------------------------- system
@router.get("/system")
def system_info(request: Request) -> dict[str, Any]:
    state = _state(request)
    state.ensure_loaded()
    info = state.engine.info()
    info["version"] = "1.0.0"
    return info


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    state = _state(request)
    active = state.jobs.active()
    return {
        "ok": state.engine.status == "ready",
        "model": state.engine.status,
        "active_job": active["id"] if active else None,
    }


# ---------------------------------------------------------------------- projects
@router.get("/projects")
def list_projects(request: Request) -> dict[str, Any]:
    return _guard(request, lambda: {"projects": _state(request).store.list_projects()})


@router.get("/projects/{pid}")
def get_project(pid: str, request: Request) -> dict[str, Any]:
    return _guard(request, _state(request).store.get_project, pid)


@router.get("/projects/{pid}/pages")
def get_pages(pid: str, request: Request) -> dict[str, Any]:
    store = _state(request).store

    def load() -> dict[str, Any]:
        project = store.get_project(pid)
        return {"pages": store.get_pages(pid), "project": project}

    return _guard(request, load)


@router.get("/projects/{pid}/mask")
def get_mask(pid: str, request: Request) -> dict[str, Any]:
    return _guard(request, _state(request).store.get_mask, pid)


@router.put("/projects/{pid}/mask")
def put_mask(pid: str, payload: MaskPayload, request: Request) -> dict[str, Any]:
    state = _state(request)
    active = state.jobs.active()
    if active and active["project_id"] == pid:
        raise HTTPException(
            status_code=400,
            detail="Идёт обработка: дождитесь окончания или остановите задачу, чтобы изменить маску.",
        )
    return _guard(
        request,
        state.store.save_mask,
        pid,
        [stroke.model_dump() for stroke in payload.strokes],
        payload.settings,
    )


@router.delete("/projects/{pid}/results")
def delete_results(pid: str, request: Request) -> dict[str, Any]:
    state = _state(request)
    active = state.jobs.active()
    if active and active["project_id"] == pid:
        raise HTTPException(
            status_code=400,
            detail="Нельзя сбросить результаты во время обработки. Сначала остановите задачу.",
        )

    def reset() -> dict[str, Any]:
        state.store.reset_results(pid)
        return {"ok": True}

    return _guard(request, reset)


@router.get("/projects/{pid}/pages/{index}/image")
def page_image(pid: str, index: int, request: Request, variant: str = "original") -> FileResponse:
    store = _state(request).store

    def resolve() -> tuple[Path, str | None]:
        if variant == "result":
            path, _project, _name = store.result_file(pid, index)
            if not path.is_file():
                raise HTTPException(status_code=404, detail="Результат для этой страницы ещё не готов.")
            return path, "image/png"
        path, _project = store.source_file(pid, index)
        return path, None

    path, media = _guard(request, resolve)
    headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    if media is None:
        return FileResponse(path, headers=headers)
    return FileResponse(path, media_type=media, headers=headers)


@router.get("/projects/{pid}/pages/{index}/thumb")
def page_thumb(pid: str, index: int, request: Request, variant: str = "original") -> FileResponse:
    store = _state(request).store
    path = _guard(
        request,
        store.ensure_thumb,
        pid,
        index,
        "result" if variant == "result" else "original",
    )
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/projects/{pid}/pages/{index}/download")
def download_page(pid: str, index: int, request: Request) -> FileResponse:
    store = _state(request).store

    def resolve() -> tuple[Path, str]:
        path, _project, source_name = store.result_file(pid, index)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="Результат для этой страницы ещё не готов.")
        return path, f"{Path(source_name).stem}.png"

    path, filename = _guard(request, resolve)
    return FileResponse(
        path,
        media_type="image/png",
        filename=filename,
        headers={"Cache-Control": "no-store"},
    )


@router.post("/projects/{pid}/open-folder")
def open_results_folder(pid: str, request: Request) -> dict[str, Any]:
    state = _state(request)

    def resolve_folder() -> Path:
        project = state.store.get_project(pid)
        if project["existing_count"] <= 0:
            raise ProjectError("Пока нет готовых PNG. Сначала запустите очистку страниц.")
        folder = Path(project["output_dir"]).resolve()
        if not folder.is_dir():
            raise ProjectError("Папка с результатами ещё не создана.")
        return folder

    folder = _guard(request, resolve_folder)
    try:
        if os.name == "nt":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Не удалось открыть проводник. Папка с PNG: {folder}",
        ) from exc
    return {"ok": True, "path": str(folder)}


# ---------------------------------------------------------------------- jobs
@router.post("/projects/{pid}/jobs")
def start_job(pid: str, payload: JobPayload, request: Request) -> dict[str, Any]:
    state = _state(request)
    return _guard(request, state.jobs.start, pid, payload.scope, payload.page_index)


@router.get("/jobs/current")
def current_job(request: Request) -> dict[str, Any]:
    return {"job": _state(request).jobs.current()}


@router.get("/jobs/{job_id}")
def get_job(job_id: str, request: Request) -> dict[str, Any]:
    return _guard(request, _state(request).jobs.get, job_id)


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    return _guard(request, _state(request).jobs.cancel, job_id)
