from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query

from scanlate.tracker.errors import AppError

from .common import ProviderError
from .service import discovery_feed, discovery_genres, discovery_meta

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


@router.get("/meta")
def api_discovery_meta() -> dict[str, Any]:
    return discovery_meta()


@router.get("/genres")
def api_discovery_genres(
    source: str = Query(default="shikimori"),
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        items = discovery_genres(source, refresh=refresh)
    except ValueError as exc:
        raise AppError(str(exc)) from exc
    except ProviderError as exc:
        raise AppError(str(exc), status_code=502) from exc
    return {"source": source, "items": items}


@router.get("/feed")
def api_discovery_feed(
    source: str = Query(default="shikimori"),
    feed: str = Query(default="announcements"),
    genre: str = Query(default=""),
    kind: str = Query(default=""),
    q: str = Query(default=""),
    page: int = Query(default=1, ge=1),
    limit: int = Query(default=24, ge=1, le=60),
    refresh: bool = Query(default=False),
    sort: str = Query(default=""),
    day: str = Query(default=""),
) -> dict[str, Any]:
    try:
        return discovery_feed(
            source,
            feed,
            genre=genre,
            kind=kind,
            query=q,
            page=page,
            limit=limit,
            refresh=refresh,
            sort=sort,
            day=day,
        )
    except ValueError as exc:
        raise AppError(str(exc)) from exc
    except ProviderError as exc:
        raise AppError(str(exc), status_code=502) from exc
