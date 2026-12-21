"""HTTP API томов библиотеки: импорт, просмотр страниц, маркеры глав, разбиение."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from scanlate.tracker.config import Config
from scanlate.tracker.errors import AppError, NotFoundError
from scanlate.tracker.models import Series, Volume
from scanlate.tracker.settings import get_settings

from .core import LibraryError, ensure_within_root, resolve_library_root
from .volumes import (
    VOLUME_STAGES,
    delete_volume,
    delete_volume_stage,
    ensure_volume_dir,
    import_volume,
    list_volumes,
    save_volume_markers,
    split_volume,
    volume_info,
    volume_pages,
)

router = APIRouter(prefix="/api/volumes", tags=["volumes"])


class VolumeImportRequest(BaseModel):
    series_id: int
    path: str = Field(min_length=1)
    number: str | float | None = None
    label: str | None = None


class MarkerItem(BaseModel):
    number: str = ""
    label: str | None = None
    title: str | None = None
    start_page: int = Field(ge=0)
    action: str | None = None
    target_chapter_id: int | None = None


class MarkersRequest(BaseModel):
    markers: list[MarkerItem] = Field(default_factory=list)


class SplitRequest(BaseModel):
    markers: list[MarkerItem] | None = None
    confirm: bool = False
    existing_action: str = "auto"  # auto | append | replace
    translation_mode: str = "auto"  # auto | after_upscale | without_upscale | none


class VolumeStageDeleteRequest(BaseModel):
    confirm: bool = False
    dry_run: bool = False
    to_trash: bool | None = None


def _config(request: Request) -> Config:
    return request.app.state.config


def _root(request: Request) -> Path:
    with request.app.state.db.session() as session:
        return resolve_library_root(session, _config(request))


def _http_error(exc: Exception) -> Exception:
    if isinstance(exc, (LibraryError, AppError)):
        return exc
    if isinstance(exc, (LookupError, ValueError)):
        return LibraryError(str(exc))
    return exc


@router.get("")
def api_list_volumes(request: Request, series_id: int | None = None) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        volumes = list_volumes(session, root, series_id=series_id)
    return {"library_root": str(root), "volumes": volumes}


@router.post("/import")
def api_import_volume(payload: VolumeImportRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            volume = import_volume(
                session,
                root,
                payload.series_id,
                payload.path,
                number=payload.number,
                label=payload.label,
            )
            return {"ok": True, "volume": volume}
    except Exception as exc:  # noqa: BLE001
        err = _http_error(exc)
        if err is exc:
            raise
        raise err from exc


def _get_volume_dir(request: Request, volume_id: int) -> tuple[Path, Volume, Series, Path]:
    root = _root(request)
    with request.app.state.db.session() as session:
        volume = session.get(Volume, volume_id)
        if volume is None:
            raise NotFoundError("Том не найден")
        series = session.get(Series, volume.series_id)
        if series is None:
            raise NotFoundError("Тайтл тома не найден")
        vdir = ensure_volume_dir(session, root, volume, series=series, create=False)
        # ensure_volume_dir обновляет folder_path; сохраняем изменения.
        session.flush()
        return root, volume, series, vdir


@router.get("/{volume_id}")
def api_get_volume(volume_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        volume = session.get(Volume, volume_id)
        if volume is None:
            raise NotFoundError("Том не найден")
        series = session.get(Series, volume.series_id)
        if series is None:
            raise NotFoundError("Тайтл тома не найден")
        info = volume_info(session, root, volume, series=series, with_pages=True)
        # Связанные главы из тома (если уже разбивали) — для быстрого перехода.
        side_path = Path(info["folder_path"]) / "volume.json" if info.get("folder_path") else None
        if side_path is not None:
            from .core import read_json

            side = read_json(side_path)
            if isinstance(side, dict):
                info["split_chapters"] = side.get("split_chapters") or []
        return info


@router.delete("/{volume_id}")
def api_delete_volume(volume_id: int, request: Request) -> dict[str, Any]:
    """Удаляет том (запись и папку) — например, когда он уже разбит на главы."""
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            settings = get_settings(session, _config(request))
            result = delete_volume(
                session,
                root,
                volume_id,
                to_trash=bool(settings.get("delete_to_trash")),
            )
            return {"ok": True, **result}
    except Exception as exc:  # noqa: BLE001
        err = _http_error(exc)
        if err is exc:
            raise
        raise err from exc


@router.put("/{volume_id}/markers")
def api_save_markers(volume_id: int, payload: MarkersRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            volume = session.get(Volume, volume_id)
            if volume is None:
                raise NotFoundError("Том не найден")
            info = save_volume_markers(
                session, root, volume_id, [m.model_dump() for m in payload.markers]
            )
            return {"ok": True, "volume": info}
    except Exception as exc:  # noqa: BLE001
        err = _http_error(exc)
        if err is exc:
            raise
        raise err from exc


@router.post("/{volume_id}/split")
def api_split_volume(volume_id: int, payload: SplitRequest, request: Request) -> dict[str, Any]:
    root = _root(request)
    try:
        with request.app.state.db.session() as session:
            markers = (
                [m.model_dump() for m in payload.markers]
                if payload.markers is not None
                else None
            )
            result = split_volume(
                session,
                root,
                volume_id,
                markers,
                confirm=payload.confirm,
                existing_action=payload.existing_action,
                translation_mode=payload.translation_mode,
            )
            return {"ok": True, **result}
    except Exception as exc:  # noqa: BLE001
        err = _http_error(exc)
        if err is exc:
            raise
        raise err from exc


@router.post("/{volume_id}/stages/{stage}/delete")
def api_delete_volume_stage(
    volume_id: int,
    stage: str,
    payload: VolumeStageDeleteRequest,
    request: Request,
) -> dict[str, Any]:
    root = _root(request)
    if stage not in VOLUME_STAGES:
        raise LibraryError(f"Неизвестный этап тома: {stage}")
    try:
        with request.app.state.db.session() as session:
            settings = get_settings(session, _config(request))
            to_trash = (
                payload.to_trash
                if payload.to_trash is not None
                else bool(settings.get("delete_to_trash"))
            )
            if payload.dry_run or not payload.confirm:
                preview = delete_volume_stage(
                    session, root, volume_id, stage, dry_run=True, to_trash=to_trash
                )
                return {"dry_run": True, "requires_confirmation": True, "preview": preview}
            result = delete_volume_stage(
                session, root, volume_id, stage, to_trash=to_trash
            )
            return {"dry_run": False, "result": result}
    except Exception as exc:  # noqa: BLE001
        err = _http_error(exc)
        if err is exc:
            raise
        raise err from exc


def _page_path(request: Request, volume_id: int, index: int) -> Path:
    root, _volume, _series, vdir = _get_volume_dir(request, volume_id)
    pages = volume_pages(vdir)
    if index < 0 or index >= len(pages):
        raise NotFoundError("Страница тома не найдена")
    path = Path(pages[index]["path"])
    ensure_within_root(path, root)
    if not path.is_file():
        raise NotFoundError("Файл страницы тома не найден")
    return path


@router.get("/{volume_id}/pages/{index}/image")
def api_volume_page_image(volume_id: int, index: int, request: Request) -> FileResponse:
    path = _page_path(request, volume_id, index)
    return FileResponse(
        path,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.get("/{volume_id}/pages/{index}/thumb")
def api_volume_page_thumb(volume_id: int, index: int, request: Request) -> FileResponse:
    path = _page_path(request, volume_id, index)
    root, volume, _series, _vdir = _get_volume_dir(request, volume_id)
    try:
        stat = path.stat()
        mtime = stat.st_mtime_ns
        size = stat.st_size
    except OSError as exc:
        raise NotFoundError("Файл страницы тома не найден") from exc
    cache_dir = _config(request).data_dir / "cleanlist" / "thumbs_volumes" / (volume.uid or str(volume.id))
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"p{index:04d}_{mtime}_{size}.jpg"
    if not cache_path.is_file() or cache_path.stat().st_size == 0:
        try:
            with Image.open(path) as im:
                im = im.convert("RGB")
                im.thumbnail((240, 340), Image.Resampling.LANCZOS)
                tmp = cache_path.with_name(f".{cache_path.name}.{os.getpid()}.tmp")
                im.save(tmp, format="JPEG", quality=84, optimize=True)
                os.replace(tmp, cache_path)
        except Exception as exc:  # noqa: BLE001
            raise NotFoundError("Не удалось построить миниатюру страницы") from exc
    return FileResponse(
        cache_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


__all__ = ["router"]
