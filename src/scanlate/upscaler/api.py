"""HTTP API апскейлера MangaJaNai (единый backend, префикс /api/upscale)."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from scanlate.tracker.config import Config
from scanlate.tracker.library import (
    LibraryError,
    chapter_dir_existing,
    delete_stage,
    delete_volume_stage,
    ensure_volume_dir,
    ensure_within_root,
    resolve_library_root,
    scan_library,
)
from scanlate.tracker.models import Chapter, Series, Volume
from scanlate.tracker.settings import get_settings

from .config import UpscalerError
from .manager import UpscalerState

router = APIRouter(prefix="/api/upscale", tags=["upscale"])


class UpscaleStageDeleteRequest(BaseModel):
    confirm: bool = False
    dry_run: bool = False
    to_trash: bool | None = None


def _config(request: Request) -> Config:
    return request.app.state.config


def _state(request: Request) -> UpscalerState:
    return request.app.state.upscaler


def _root(request: Request) -> Path:
    with request.app.state.db.session() as session:
        return resolve_library_root(session, _config(request))


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, UpscalerError):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    if isinstance(exc, LibraryError):
        return HTTPException(status_code=exc.status_code, detail=exc.detail)
    return HTTPException(status_code=400, detail=str(exc))


def _open_in_explorer(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


@router.get("/system")
def api_upscale_system(request: Request) -> dict[str, Any]:
    return _state(request).system_info()


@router.get("/chapters")
def api_upscale_chapters(request: Request) -> dict[str, Any]:
    root = _root(request)
    return {
        "library_root": str(root),
        "chapters": _state(request).list_chapters(root),
    }


@router.get("/volumes")
def api_upscale_volumes(request: Request) -> dict[str, Any]:
    root = _root(request)
    return {
        "library_root": str(root),
        "volumes": _state(request).list_volumes(root),
    }


@router.get("/chapters/{chapter_id}")
def api_upscale_chapter_info(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    return {"chapter": _state(request).get_chapter_info(root, chapter_id)}


@router.get("/volumes/{volume_id}")
def api_upscale_volume_info(volume_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    return {"volume": _state(request).get_volume_info(root, volume_id)}


@router.get("/jobs/current")
def api_upscale_current_job(request: Request) -> dict[str, Any]:
    state = _state(request)
    return {"job": state.current(), "queue": state.queued()}


@router.post("/cancel")
def api_upscale_cancel_current(request: Request) -> dict[str, Any]:
    try:
        return _state(request).cancel_active()
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/queue/cancel")
def api_upscale_cancel_queue(request: Request) -> dict[str, Any]:
    try:
        return _state(request).cancel_queue()
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.get("/jobs/{job_id}")
def api_upscale_job(job_id: str, request: Request) -> dict[str, Any]:
    try:
        return _state(request).get(job_id)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/jobs/{job_id}/cancel")
def api_upscale_cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    try:
        return _state(request).cancel(job_id)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/chapters/start-missing")
def api_upscale_start_missing(request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        return _state(request).start_missing_chapters(root)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/chapters/{chapter_id}/start")
def api_upscale_start(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        return _state(request).start_chapter(chapter_id, root)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/volumes/{volume_id}/start")
def api_upscale_start_volume(volume_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        return _state(request).start_volume(volume_id, root)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/volumes/{volume_id}/open-folder")
def api_upscale_open_volume_folder(volume_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            volume = session.get(Volume, volume_id)
            if volume is None:
                raise UpscalerError("Том не найден", status_code=404)
            series = session.get(Series, volume.series_id)
            vdir = ensure_volume_dir(session, root, volume, series=series, create=False)
        if not vdir.is_dir():
            raise UpscalerError("Папка тома ещё не создана", status_code=404)
        raw_dir = vdir / "raw"
        target = raw_dir if raw_dir.is_dir() else vdir
        target = ensure_within_root(target, root)
        if not target.is_dir():
            raise UpscalerError("Папка исходников ещё не создана", status_code=404)
        _open_in_explorer(target)
        return {"ok": True, "path": str(target)}
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/volumes/{volume_id}/delete")
def api_upscale_delete_volume_stage(
    volume_id: int,
    payload: UpscaleStageDeleteRequest,
    request: Request,
) -> dict[str, Any]:
    state = _state(request)
    if state.has_active_volume(volume_id):
        raise HTTPException(
            status_code=409,
            detail="Идёт апскейл этого тома — сначала остановите задачу.",
        )
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            settings = get_settings(session, _config(request))
            to_trash = (
                payload.to_trash if payload.to_trash is not None else bool(settings.get("delete_to_trash"))
            )
            if payload.dry_run or not payload.confirm:
                preview = delete_volume_stage(
                    session, root, volume_id, "upscale", dry_run=True, to_trash=to_trash
                )
                return {"dry_run": True, "requires_confirmation": True, "preview": preview}
            result = delete_volume_stage(
                session, root, volume_id, "upscale", to_trash=to_trash
            )
            return {"dry_run": False, "result": result}
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/chapters/{chapter_id}/open-folder")
def api_upscale_open_folder(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            chapter = session.get(Chapter, chapter_id)
            if chapter is None:
                raise UpscalerError("Глава не найдена", status_code=404)
            cdir = chapter_dir_existing(root, chapter, scan_library(root), session=session)
        if cdir is None:
            raise UpscalerError("Папка главы ещё не создана", status_code=404)
        raw_dir = cdir / "raw"
        target = raw_dir if raw_dir.is_dir() else cdir
        target = ensure_within_root(target, root)
        if not target.is_dir():
            raise UpscalerError("Папка исходников ещё не создана", status_code=404)
        _open_in_explorer(target)
        return {"ok": True, "path": str(target)}
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


@router.post("/chapters/{chapter_id}/delete")
def api_upscale_delete_stage(
    chapter_id: int,
    payload: UpscaleStageDeleteRequest,
    request: Request,
) -> dict[str, Any]:
    state = _state(request)
    if state.has_active_chapter(chapter_id):
        raise HTTPException(
            status_code=409,
            detail="Идёт апскейл этой главы — сначала остановите задачу.",
        )
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            settings = get_settings(session, _config(request))
            to_trash = (
                payload.to_trash if payload.to_trash is not None else bool(settings.get("delete_to_trash"))
            )
            if payload.dry_run or not payload.confirm:
                preview = delete_stage(session, root, chapter_id, "upscale", dry_run=True, to_trash=to_trash)
                return {"dry_run": True, "requires_confirmation": True, "preview": preview}
            result = delete_stage(session, root, chapter_id, "upscale", to_trash=to_trash)
            return {"dry_run": False, "result": result}
    except Exception as exc:  # noqa: BLE001
        raise _http_error(exc) from exc


__all__ = ["router"]
