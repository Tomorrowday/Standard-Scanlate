"""HTTP API раздела «Просмотр»: список готовых глав, страницы и заметки вычитки."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import BaseModel, Field

from scanlate.tracker.config import Config
from scanlate.tracker.errors import NotFoundError

from .core import resolve_library_root
from .review import (
    get_review_chapter,
    get_review_page_path,
    get_review_thumb_source,
    list_review_chapters,
    reset_chapter_review,
    set_chapter_review,
    set_page_review,
)

router = APIRouter(prefix="/api/review", tags=["review"])


class PageReviewRequest(BaseModel):
    status: Literal["ok", "issue", "unchecked"] = "unchecked"
    comment: str = Field(default="", max_length=10000)
    last_page: int | None = Field(default=None, ge=0)


class ChapterReviewUpdate(BaseModel):
    status: Literal["new", "in_progress", "done"] | None = None
    last_page: int | None = Field(default=None, ge=0)


def _config(request: Request) -> Config:
    return request.app.state.config


def _root(request: Request) -> Path:
    with request.app.state.db.session() as session:
        return resolve_library_root(session, _config(request))


def _page_urls(chapter_id: int, pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for page in pages:
        item = dict(page)
        index = int(item["index"])
        version = item.get("mtime_ns") or 0
        item["url"] = (
            f"/api/review/chapters/{chapter_id}/pages/{index}/image?v={version}"
        )
        item["thumb_url"] = (
            f"/api/review/chapters/{chapter_id}/pages/{index}/thumb?v={version}"
        )
        result.append(item)
    return result


@router.get("/chapters")
def api_review_chapters(request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        chapters = list_review_chapters(session, root)
    for item in chapters:
        chapter_id = int(item["chapter_id"])
        version = item.get("cover_version") or 0
        item["cover_url"] = (
            f"/api/review/chapters/{chapter_id}/pages/0/thumb?v={version}"
        )
        item.pop("cover_version", None)
    return {"library_root": str(root), "chapters": chapters}


@router.get("/chapters/{chapter_id}")
def api_review_chapter(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        data = get_review_chapter(session, root, chapter_id)
    data["pages"] = _page_urls(chapter_id, data["pages"])
    return data


@router.get("/chapters/{chapter_id}/pages/{index}/image")
def api_review_page_image(
    chapter_id: int, index: int, request: Request
) -> FileResponse:
    root = _root(request)
    with request.app.state.db.session() as session:
        path = get_review_page_path(session, root, chapter_id, index)
    return FileResponse(path, headers={"Cache-Control": "no-cache"})


@router.get("/chapters/{chapter_id}/pages/{index}/thumb")
def api_review_page_thumb(
    chapter_id: int, index: int, request: Request
) -> FileResponse:
    root = _root(request)
    with request.app.state.db.session() as session:
        path, cache_key, mtime_ns, size = get_review_thumb_source(
            session, root, chapter_id, index
        )
    cache_dir = _config(request).data_dir / "cleanlist" / "thumbs" / "review" / cache_key
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"p{index:04d}_{mtime_ns}_{size}.jpg"
    if not cache_path.is_file() or cache_path.stat().st_size == 0:
        try:
            with Image.open(path) as image:
                image = image.convert("RGB")
                image.thumbnail((240, 340), Image.Resampling.LANCZOS)
                tmp = cache_path.with_name(
                    f".{cache_path.name}.{os.getpid()}.tmp"
                )
                image.save(tmp, format="JPEG", quality=84, optimize=True)
                os.replace(tmp, cache_path)
        except Exception as exc:  # noqa: BLE001
            raise NotFoundError("Не удалось построить миниатюру страницы") from exc
    return FileResponse(
        cache_path,
        media_type="image/jpeg",
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.put("/chapters/{chapter_id}/pages/{index}")
def api_review_update_page(
    chapter_id: int,
    index: int,
    payload: PageReviewRequest,
    request: Request,
) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        review = set_page_review(
            session,
            root,
            chapter_id,
            index,
            status=payload.status,
            comment=payload.comment,
            last_page=payload.last_page,
        )
    return {"review": review}


@router.patch("/chapters/{chapter_id}")
def api_review_update_chapter(
    chapter_id: int,
    payload: ChapterReviewUpdate,
    request: Request,
) -> dict[str, Any]:
    root = _root(request)
    fields = payload.model_dump(exclude_unset=True)
    with request.app.state.db.session() as session:
        review = set_chapter_review(
            session,
            root,
            chapter_id,
            status=fields.get("status"),
            last_page=fields.get("last_page"),
        )
    return {"review": review}


@router.delete("/chapters/{chapter_id}")
def api_review_reset(chapter_id: int, request: Request) -> dict[str, Any]:
    root = _root(request)
    with request.app.state.db.session() as session:
        review = reset_chapter_review(session, root, chapter_id)
    return {"review": review}


__all__ = ["router"]
