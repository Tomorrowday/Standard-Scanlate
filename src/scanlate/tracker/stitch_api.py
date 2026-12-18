"""API склейки разворотов — шаг после перевода (готовые страницы → разворот)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .config import Config
from .errors import AppError, NotFoundError
from .library import (
    LibraryError,
    chapter_dir_for_path,
    chapter_translated_dir,
    ensure_within_root,
    ensure_uid,
    read_json,
    refresh_chapter_sidecar,
    resolve_library_root,
    scan_library,
    set_stage_state,
)
from .models import Chapter, Series
from .services.stitching import (
    combined_size,
    natural_key,
    output_name,
    stitch_pair,
)
from .services.tracker import IMAGE_EXTENSIONS, list_directory_images

router = APIRouter(prefix="/api/stitch", tags=["stitch"])


class StitchRequest(BaseModel):
    left: str = Field(min_length=1)
    right: str = Field(min_length=1)
    max_side: int = Field(default=3000, ge=0, le=20000)
    delete_sources: bool = False


class OpenFolderRequest(BaseModel):
    path: str = Field(min_length=1)


def _config(request: Request) -> Config:
    return request.app.state.config


def _library_root(request: Request) -> Path:
    config = _config(request)
    with request.app.state.db.session() as session:
        return resolve_library_root(session, config)


def _resolve(request: Request, value: str) -> Path:
    text = value.strip().strip('"')
    if not text:
        raise AppError("Путь не указан")
    root = _library_root(request)
    try:
        return ensure_within_root(Path(text).expanduser() if Path(text).is_absolute() else root / Path(text), root)
    except LibraryError as exc:
        raise AppError(exc.detail) from exc


def _image_url(path: Path, version: int | None = None) -> str:
    url = f"/api/stitch/image?path={quote(str(path))}"
    if version is not None:
        url += f"&v={version}"
    return url


def _page_info(path: Path) -> dict[str, Any] | None:
    try:
        stat = path.stat()
        with Image.open(path) as image:
            width, height = image.size
    except Exception:
        return None
    return {
        "name": path.name,
        "path": str(path),
        "width": width,
        "height": height,
        "size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "url": _image_url(path, stat.st_mtime_ns),
    }


def _safe_image(request: Request, value: str) -> Path:
    path = _resolve(request, value)
    if path.suffix.lower() not in IMAGE_EXTENSIONS:
        raise AppError("Файл не является изображением")
    if not path.is_file():
        raise NotFoundError(f"Файл не найден: {path}")
    return path


def _open_in_explorer(path: Path) -> None:
    try:
        if os.name == "nt":
            if path.is_file():
                subprocess.Popen(f'explorer /select,"{path}"')
            else:
                os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception as exc:  # noqa: BLE001
        raise AppError(f"Не удалось открыть проводник: {path}") from exc


# ---------------------------------------------------------------------- источники
@router.get("/folders")
def list_folders(request: Request) -> list[dict[str, Any]]:
    """Папки для склейки по главам библиотеки: только итоговый translated."""
    config = _config(request)
    with request.app.state.db.session() as session:
        chapters = list(
            session.scalars(
                select(Chapter)
                .options(selectinload(Chapter.series))
                .join(Series, Series.id == Chapter.series_id)
                .order_by(Series.id, Chapter.id)
            ).all()
        )
    root = _library_root(request)
    index = scan_library(root)
    result: list[dict[str, Any]] = []
    for chapter in chapters:
        cdir = index.chapters_by_uid.get(chapter.uid or "")
        if cdir is None and chapter.raw_path:
            try:
                rp = ensure_within_root(chapter.raw_path, root)
                cdir = rp.parent if rp.name.lower() == "raw" else None
            except LibraryError:
                cdir = None
        if cdir is None or not cdir.is_dir():
            continue
        folder = chapter_translated_dir(cdir)
        if not folder.is_dir():
            continue
        try:
            pages = list_directory_images(folder)
        except AppError:
            continue
        series = chapter.series
        title = (series.title_ru or series.title_original) if series else f"Тайтл {chapter.series_id}"
        result.append(
            {
                "chapter_id": chapter.id,
                "series_id": chapter.series_id,
                "series_title": title,
                "chapter_label": f"{chapter.label} · translated",
                "stage": "translated",
                "number": chapter.number,
                "folder": str(folder),
                "pages_count": len(pages),
                "released": chapter.released,
                "downloaded": chapter.downloaded,
                "translated": chapter.translated,
                "published": chapter.published,
            }
        )
    result.sort(
        key=lambda item: (
            item["series_id"],
            item["number"] is None,
            item["number"] or 0,
            item["chapter_id"],
        )
    )
    return result


def _require_translated_folder(request: Request, path: Path) -> Path:
    root = _library_root(request)
    chapter_dir = chapter_dir_for_path(root, path)
    if chapter_dir is None:
        raise AppError("Папка должна находиться внутри главы библиотеки")
    expected = ensure_within_root(chapter_translated_dir(chapter_dir), root)
    if not path.is_dir():
        raise NotFoundError(f"Папка не найдена: {path}")
    if path.resolve() != expected.resolve():
        raise AppError("В склейке страниц доступны только папки translated")
    return path


@router.get("/pages")
def list_pages(request: Request, folder: str) -> dict[str, Any]:
    """Список страниц изображений в папке translated главы (естественная сортировка)."""
    path = _require_translated_folder(request, _resolve(request, folder))
    files = sorted(
        (
            entry
            for entry in path.iterdir()
            if entry.is_file() and not entry.name.startswith(".") and entry.suffix.lower() in IMAGE_EXTENSIONS
        ),
        key=lambda entry: natural_key(entry.name),
    )
    pages = [info for info in (_page_info(file) for file in files) if info is not None]
    return {"folder": str(path), "pages": pages}


@router.get("/image")
def get_image(request: Request, path: str) -> FileResponse:
    file = _safe_image(request, path)
    return FileResponse(file, headers={"Cache-Control": "no-cache"})


# ---------------------------------------------------------------------- действия
@router.post("")
def stitch(request: Request, payload: StitchRequest) -> dict[str, Any]:
    """Склеивает две страницы в папке translated, сохраняя результат рядом с ними.

    ``2.png`` + ``3.png`` → ``2-3.png`` в той же папке этапа; отдельного этапа
    «готовые развороты» нет. Исходные страницы по умолчанию остаются на месте,
    а при ``delete_sources=True`` удаляются после успешной склейки. Склейка
    доступна только для папок ``translated``.
    """
    root = _library_root(request)
    left = _safe_image(request, payload.left)
    right = _safe_image(request, payload.right)
    left_chapter = chapter_dir_for_path(root, left)
    right_chapter = chapter_dir_for_path(root, right)
    if left_chapter is None or left_chapter != right_chapter:
        raise AppError("Страницы для склейки должны находиться в папке одной главы библиотеки")
    chapter_dir = ensure_within_root(left_chapter, root)
    if left.parent != right.parent:
        raise AppError("Обе страницы для склейки должны лежать в одной папке этапа")
    work_dir = ensure_within_root(left.parent, root)
    expected_dir = ensure_within_root(chapter_translated_dir(chapter_dir), root)
    if work_dir.resolve() != expected_dir.resolve():
        raise AppError("В склейке страниц доступны только папки translated")
    target = work_dir / output_name(left, right)
    source_width, source_height = combined_size(left, right)
    tmp_target = work_dir / f".{target.stem}.{os.getpid()}.tmp{target.suffix}"
    try:
        width, height, out_path = stitch_pair(left, right, payload.max_side, tmp_target)
        os.replace(tmp_target, target)
        out_path = target
    except Exception as exc:  # noqa: BLE001
        try:
            if tmp_target.exists():
                tmp_target.unlink()
        except OSError:
            pass
        raise AppError(f"Не удалось склеить: {exc}") from exc
    replaced: list[str] = []
    preserved: list[str] = []
    for page in (left, right):
        if page == target:
            continue
        if not payload.delete_sources:
            preserved.append(str(page))
            continue
        try:
            page.unlink()
            replaced.append(str(page))
        except OSError:
            pass
    # Обновляем sidecar главы; отдельного статуса final больше нет.
    sidecar = read_json(chapter_dir / "chapter.json")
    with request.app.state.db.session() as session:
        chapter = None
        if isinstance(sidecar, dict) and sidecar.get("tracker_chapter_id") is not None:
            chapter = session.get(Chapter, int(sidecar["tracker_chapter_id"]))
        elif isinstance(sidecar, dict) and sidecar.get("uid"):
            chapter = session.scalar(select(Chapter).where(Chapter.uid == sidecar["uid"]))
        if chapter is not None:
            try:
                uid = ensure_uid(session, chapter)
                if work_dir.name.casefold() == "translated":
                    set_stage_state(session, uid, "translation_translated", "ready")
            except Exception:
                pass
            series = session.get(Series, chapter.series_id)
            refresh_chapter_sidecar(chapter_dir, root=root, session=session, chapter=chapter, series=series)
        else:
            refresh_chapter_sidecar(chapter_dir, root=root)
    stat = out_path.stat()
    return {
        "output": str(out_path),
        "filename": out_path.name,
        "folder": str(out_path.parent),
        "width": width,
        "height": height,
        "source_width": source_width,
        "source_height": source_height,
        "scaled": (width, height) != (source_width, source_height),
        "preview_url": _image_url(out_path, stat.st_mtime_ns),
        "replaced": replaced,
        "preserved_originals": preserved,
    }


@router.post("/open-folder")
def open_folder(request: Request, payload: OpenFolderRequest) -> dict[str, Any]:
    path = _resolve(request, payload.path)
    if not path.exists():
        raise NotFoundError(f"Файл или папка не найдены: {path}")
    _open_in_explorer(path)
    return {"ok": True, "path": str(path)}
