"""API библиотечного слоя (список глав/этапов, удаление, мусор, кэш, корзина, перепривязка корня)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from scanlate.library import (
    LibraryError,
    cache_overview,
    check_integrity,
    clean_garbage,
    clear_cache,
    delete_series_stage,
    delete_stage,
    disk_usage,
    empty_trash,
    find_garbage,
    get_chapter_library_info,
    list_library,
    rebind_library_root,
    reconcile_chapter_statuses,
    resolve_library_root,
    tracker_outside_paths,
    trash_overview,
)
from .config import Config
from .settings import get_settings

router = APIRouter(prefix="/api/library", tags=["library"])


class StageDeleteRequest(BaseModel):
    confirm: bool = False
    dry_run: bool = False
    confirm_legacy: bool = False
    to_trash: bool | None = None


class GarbageCleanRequest(BaseModel):
    paths: list[str] | None = None
    confirm: bool = False
    to_trash: bool | None = None


class CacheCleanRequest(BaseModel):
    target: str = "thumbs"
    chapter_id: int | None = None
    confirm: bool = False


class TrashEmptyRequest(BaseModel):
    confirm: bool = False


class RebindRequest(BaseModel):
    old_root: str | None = None
    new_root: str = Field(min_length=1)
    apply: bool = False


def _config(request: Request) -> Config:
    return request.app.state.config


def _root(request: Request) -> Path:
    with request.app.state.db.session() as session:
        return resolve_library_root(session, _config(request))


def _thumbs_dir(request: Request) -> Path:
    return _config(request).data_dir / "cleanlist" / "thumbs"


@router.get("")
def api_library_tree(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        series_list = list_library(session, root, thumbs_dir=_thumbs_dir(request))
        chapters = [ch for s in series_list for ch in s["chapters"]]
        return {
            "library_root": str(root),
            "series_count": len(series_list),
            "chapters_count": len(chapters),
            "total_files": sum(s["total_files"] for s in series_list),
            "total_bytes": sum(s["total_bytes"] for s in series_list),
            "disk": disk_usage(root),
            "cache": cache_overview(session, root, _thumbs_dir(request)),
            "series": series_list,
        }


@router.get("/summary")
def api_library_summary(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        series_list = list_library(session, root, thumbs_dir=_thumbs_dir(request))
        return {
            "library_root": str(root),
            "series_count": len(series_list),
            "chapters_count": sum(len(s["chapters"]) for s in series_list),
            "total_files": sum(s["total_files"] for s in series_list),
            "total_bytes": sum(s["total_bytes"] for s in series_list),
            "disk": disk_usage(root),
            "cache": cache_overview(session, root, _thumbs_dir(request)),
            "violations": tracker_outside_paths(session, root),
        }


@router.get("/chapters/{chapter_id}")
def api_library_chapter(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        return get_chapter_library_info(
            session, root, chapter_id, thumbs_dir=_thumbs_dir(request)
        )


@router.post("/chapters/{chapter_id}/stages/{stage}/delete")
def api_library_delete_stage(
    chapter_id: int, stage: str, payload: StageDeleteRequest, request: Request
) -> dict[str, Any]:
    root = _root(request)
    upscaler = getattr(request.app.state, "upscaler", None)
    if stage == "upscale" and upscaler is not None and upscaler.has_active_chapter(chapter_id):
        raise LibraryError("Идёт апскейл этой главы — сначала остановите задачу.")
    with request.app.state.db.session() as session:
        settings = get_settings(session, _config(request))
        to_trash = payload.to_trash if payload.to_trash is not None else bool(settings.get("delete_to_trash"))
        if payload.dry_run or not payload.confirm:
            preview = delete_stage(
                session,
                root,
                chapter_id,
                stage,
                dry_run=True,
                to_trash=to_trash,
            )
            return {"dry_run": True, "requires_confirmation": True, "preview": preview}
        result = delete_stage(
            session,
            root,
            chapter_id,
            stage,
            to_trash=to_trash,
            confirm_legacy=payload.confirm_legacy,
        )
        return {"dry_run": False, "result": result}


@router.post("/series/{series_id}/stages/{stage}/delete")
def api_library_delete_series_stage(
    series_id: int, stage: str, payload: StageDeleteRequest, request: Request
) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        settings = get_settings(session, _config(request))
        to_trash = payload.to_trash if payload.to_trash is not None else bool(settings.get("delete_to_trash"))
        if payload.dry_run or not payload.confirm:
            preview = delete_series_stage(
                session,
                root,
                series_id,
                stage,
                dry_run=True,
                to_trash=to_trash,
            )
            return {"dry_run": True, "requires_confirmation": True, "preview": preview}
        result = delete_series_stage(
            session,
            root,
            series_id,
            stage,
            to_trash=to_trash,
        )
        return {"dry_run": False, "result": result}


@router.get("/garbage")
def api_library_garbage(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        report = find_garbage(session, root)
        settings = get_settings(session, _config(request))
        report["delete_to_trash"] = bool(settings.get("delete_to_trash"))
        return report


@router.post("/garbage/clean")
def api_library_clean_garbage(payload: GarbageCleanRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        settings = get_settings(session, _config(request))
        to_trash = payload.to_trash if payload.to_trash is not None else bool(settings.get("delete_to_trash"))
        if not payload.confirm:
            preview = clean_garbage(session, root, payload.paths, apply=False, to_trash=to_trash)
            return {"dry_run": True, "requires_confirmation": True, **preview}
        return {
            "dry_run": False,
            **clean_garbage(session, root, payload.paths, apply=True, to_trash=to_trash),
        }


@router.get("/cache")
def api_library_cache(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        return cache_overview(session, root, _thumbs_dir(request))


@router.post("/cache/clean")
def api_library_clean_cache(payload: CacheCleanRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        if not payload.confirm:
            preview = clear_cache(
                session,
                root,
                _thumbs_dir(request),
                target=payload.target,
                chapter_id=payload.chapter_id,
                apply=False,
            )
            return {"dry_run": True, "requires_confirmation": True, "preview": preview}
        result = clear_cache(
            session,
            root,
            _thumbs_dir(request),
            target=payload.target,
            chapter_id=payload.chapter_id,
            apply=True,
        )
        return {"dry_run": False, "result": result}


@router.get("/trash")
def api_library_trash(request: Request) -> dict[str, Any]:
    return trash_overview(_root(request))


@router.post("/trash/clean")
def api_library_empty_trash(payload: TrashEmptyRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    if not payload.confirm:
        preview = trash_overview(root)
        return {"dry_run": True, "requires_confirmation": True, "preview": preview}
    return {"dry_run": False, "result": empty_trash(root)}


@router.get("/integrity")
def api_library_integrity(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        return check_integrity(session, root)


class RecountRequest(BaseModel):
    apply: bool = True


@router.post("/recount")
def api_library_recount(payload: RecountRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        return reconcile_chapter_statuses(session, root, apply=payload.apply)


@router.post("/rebind-root")
def api_library_rebind_root(payload: RebindRequest, request: Request) -> dict[str, Any]:
    config = _config(request)
    root = _root(request)
    old_root = Path(payload.old_root).expanduser().resolve() if payload.old_root else root
    if str(config.db_url).startswith("sqlite:///"):
        db_file = Path(str(config.db_url)[len("sqlite:///"):])
    else:
        raise LibraryError("Перепривязка корня доступна только для файловой SQLite-БД")
    return rebind_library_root(
        db_file,
        old_root,
        payload.new_root,
        apply=payload.apply,
    )
