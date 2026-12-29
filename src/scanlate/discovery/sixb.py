from __future__ import annotations

from typing import Any

from scanlate.tracker.config import Config
from scanlate.tracker.sources.sixb import SixBClient, SixBApiError

from .common import ProviderError, TtlCache, clean_title, date_part, make_item

SITE_BASE = "https://6b-manga.com"
FEEDS = [
    {"id": "new", "name": "Новые тайтлы"},
    {"id": "popular", "name": "Популярное (главная)"},
]
KINDS = [
    {"value": "series", "label": "Серия"},
    {"value": "oneshot", "label": "Ваншот"},
]
DAYS = [
    {"id": "mon", "name": "Понедельник"},
    {"id": "tue", "name": "Вторник"},
    {"id": "wed", "name": "Среда"},
    {"id": "thu", "name": "Четверг"},
    {"id": "fri", "name": "Пятница"},
    {"id": "sat", "name": "Суббота"},
    {"id": "sun", "name": "Воскресенье"},
]
STATUS_MAP = {
    "ongoing": ("ongoing", "Выходит"),
    "completed": ("completed", "Завершён"),
    "hiatus": ("hiatus", "Приостановлен"),
    "cancelled": ("completed", "Отменён"),
}
CACHE = TtlCache()


def _cover_url(work: dict[str, Any]) -> str | None:
    for key in ("portrait", "thumbnail", "key_visual", "banner"):
        image = work.get(key)
        if not isinstance(image, dict):
            continue
        urls = image.get("urls")
        if isinstance(urls, dict):
            for fmt in ("webp", "avif", "jpg", "png"):
                value = urls.get(fmt)
                if isinstance(value, str) and value:
                    return value
            for value in urls.values():
                if isinstance(value, str) and value:
                    return value
        direct = image.get("url")
        if isinstance(direct, str) and direct:
            return direct
    return None


def _client() -> SixBClient:
    return SixBClient(Config.from_env())


def _to_item(work: dict[str, Any], *, day: str = "") -> dict[str, Any] | None:
    work_id = str(work.get("id") or "").strip()
    title = clean_title(work.get("display_title") or work.get("title"))
    if not work_id or not title:
        return None
    kind_raw = str(work.get("kind") or "series").strip().lower()
    kind = "one_shot" if kind_raw in ("oneshot", "one_shot", "short") else "manga"
    status_raw = str(work.get("serial_status") or "ongoing").strip().lower()
    status, status_name = STATUS_MAP.get(status_raw, (status_raw or "ongoing", "Выходит"))
    authors = work.get("authors")
    author = None
    if isinstance(authors, list):
        names = [
            clean_title(a.get("display_name"))
            for a in authors
            if isinstance(a, dict) and clean_title(a.get("display_name"))
        ]
        author = ", ".join(names) if names else None
    next_date = date_part(work.get("next_update_on"))
    updated = date_part(work.get("latest_chapter_published_at"))
    weekday = str(work.get("publish_weekday") or "").lower() or None
    return make_item(
        source="6b",
        source_name="6B Manga",
        external_id=work_id,
        title=title,
        url=f"{SITE_BASE}/w/{work_id}",
        cover_url=_cover_url(work),
        description=clean_title(work.get("synopsis") or work.get("description")),
        genres=[],
        kind=kind,
        status=status,
        status_name=status_name,
        updated_at=updated,
        author=author,
        next_update=next_date,
        next_update_date=next_date,
        day=day or weekday,
    )


def _matches(item: dict[str, Any], *, kind: str, day: str, query: str) -> bool:
    if kind and item.get("kind") != ("one_shot" if kind in ("oneshot", "one_shot") else "manga"):
        return False
    if day and (item.get("day") or "") != day:
        return False
    if query:
        q = query.casefold()
        hay = f"{item.get('title', '')} {item.get('author') or ''}".casefold()
        if q not in hay:
            return False
    return True


def _fetch_works(
    client: SixBClient,
    *,
    kind: str,
    day: str,
    query: str,
    page: int,
    limit: int,
) -> dict[str, Any]:
    if query:
        payload = client.get("/search", params={"q": query})
        if payload.status_code != 200:
            raise ProviderError(f"6B: поиск вернул HTTP {payload.status_code}")
        data = payload.json() if payload.content else {}
        rows = data.get("data") if isinstance(data, dict) else []
        items = [_to_item(w, day=day) for w in rows or [] if isinstance(w, dict)]
        items = [it for it in items if it and _matches(it, kind=kind, day=day, query=query)]
        total = len(items)
        start = (page - 1) * limit
        sliced = items[start : start + limit]
        return {
            "items": sliced,
            "page": page,
            "limit": limit,
            "total": total,
            "has_more": start + limit < total,
        }

    params: dict[str, Any] = {"limit": min(100, max(1, limit))}
    if kind:
        params["kind"] = "oneshot" if kind in ("oneshot", "one_shot") else "series"
    if day:
        params["publish_weekday"] = day
    cursor: str | None = None
    for _ in range(max(0, page - 1)):
        probe = client.get("/works", params={**params, **({"cursor": cursor} if cursor else {})})
        if probe.status_code != 200:
            break
        probe_payload = probe.json()
        cursor = (probe_payload or {}).get("next_cursor") if isinstance(probe_payload, dict) else None
        if not cursor:
            return {"items": [], "page": page, "limit": limit, "total": 0, "has_more": False}
    req_params = dict(params)
    if cursor:
        req_params["cursor"] = cursor
    response = client.get("/works", params=req_params)
    if response.status_code != 200:
        raise ProviderError(f"6B: список работ вернул HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("6B: API вернул не JSON") from exc
    rows = payload.get("data") if isinstance(payload, dict) else []
    items = [_to_item(w, day=day) for w in rows or [] if isinstance(w, dict)]
    items = [it for it in items if it and _matches(it, kind=kind, day=day, query="")]
    return {
        "items": items,
        "page": page,
        "limit": limit,
        "total": None,
        "has_more": bool(isinstance(payload, dict) and payload.get("next_cursor")),
    }


def _fetch_popular(
    client: SixBClient,
    *,
    kind: str,
    day: str,
    query: str,
    page: int,
    limit: int,
) -> dict[str, Any]:
    response = client.get("/home")
    if response.status_code != 200:
        raise ProviderError(f"6B: главная вернула HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("6B: главная вернула не JSON") from exc
    rows = payload.get("hero") if isinstance(payload, dict) else []
    items = [_to_item(w, day=day) for w in rows or [] if isinstance(w, dict)]
    items = [it for it in items if it and _matches(it, kind=kind, day=day, query=query)]
    total = len(items)
    start = (page - 1) * limit
    return {
        "items": items[start : start + limit],
        "page": page,
        "limit": limit,
        "total": total,
        "has_more": start + limit < total,
    }


def fetch_genres(*, refresh: bool = False) -> list[dict[str, Any]]:
    return []


def fetch_feed(
    feed: str,
    *,
    genre: str = "",
    kind: str = "",
    query: str = "",
    page: int = 1,
    limit: int = 24,
    refresh: bool = False,
    sort: str = "",
    day: str = "",
) -> dict[str, Any]:
    cache_key = f"{feed}|{kind}|{day}|{query.casefold()}|{page}|{limit}"
    if not refresh:
        cached = CACHE.get(cache_key)
        if cached is not None:
            return cached
    try:
        with _client() as client:
            if feed == "popular":
                payload = _fetch_popular(
                    client, kind=kind, day=day, query=query, page=page, limit=limit
                )
            else:
                payload = _fetch_works(
                    client, kind=kind, day=day, query=query, page=page, limit=limit
                )
    except SixBApiError as exc:
        raise ProviderError(f"6B недоступен: {exc}") from exc
    except ProviderError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise ProviderError(f"Не удалось загрузить каталог 6B: {exc}") from exc
    CACHE.set(cache_key, payload, 600.0)
    return payload


__all__ = ["FEEDS", "KINDS", "DAYS", "CACHE", "fetch_feed", "fetch_genres", "SITE_BASE"]
