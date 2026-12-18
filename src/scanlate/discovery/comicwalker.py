from __future__ import annotations

import json
from typing import Any

from .common import (
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    fetch_parallel,
    get_json,
    make_item,
    parse_int,
    parse_slash_date,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://comic-walker.com"
API_BASE = f"{SITE_BASE}/api"
LIST_ENDPOINT = f"{API_BASE}/topics/new-serials/works"
DETAIL_ENDPOINT = f"{API_BASE}/contents/details/work"
FEEDS = [{"id": "new", "name": "Новые тайтлы"}]
KINDS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
STATUS_MAP = {
    "ongoing": ("ongoing", "Выходит"),
    "completed": ("completed", "Завершён"),
    "hiatus": ("hiatus", "Приостановлен"),
}
CACHE = TtlCache()
CATALOG_TTL = 900.0


def _load_new_serials() -> list[dict[str, Any]]:
    resources: list[dict[str, Any]] = []
    offset = 0
    limit = 50
    while offset < 300:
        payload = get_json(
            LIST_ENDPOINT,
            params={"limit": limit, "offset": offset},
            referer=SITE_BASE + "/",
        )
        chunk = payload.get("resources") if isinstance(payload, dict) else None
        if not isinstance(chunk, list) or not chunk:
            break
        resources.extend(item for item in chunk if isinstance(item, dict))
        total = parse_int((payload.get("pagination") or {}).get("total")) or len(resources)
        if len(resources) >= total or len(chunk) < limit:
            break
        offset += limit
    return resources


def _load_details(resources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    codes = [str(item.get("code") or "") for item in resources]
    urls = [f"{DETAIL_ENDPOINT}?workCode={code}" for code in codes if code]
    pages = fetch_parallel(urls, referer=SITE_BASE + "/", workers=6)
    details: list[dict[str, Any]] = []
    index = 0
    for code in codes:
        if not code:
            details.append({})
            continue
        page = pages[index] if index < len(pages) else None
        index += 1
        if not page:
            details.append({})
            continue
        try:
            payload = json.loads(page)
        except ValueError:
            details.append({})
            continue
        work = payload.get("work") if isinstance(payload, dict) else None
        details.append(work if isinstance(work, dict) else {})
    return details


def _genres_from_work(work: dict[str, Any]) -> list[str]:
    genres: list[str] = []
    for key in ("genre", "subGenre"):
        value = work.get(key)
        if isinstance(value, dict):
            name = clean_title(value.get("name"))
            if name and name not in genres:
                genres.append(name)
    for tag in work.get("tags") or []:
        if not isinstance(tag, dict):
            continue
        name = clean_title(tag.get("name"))
        if name and name not in genres:
            genres.append(name)
    return genres


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        resources = _load_new_serials()
        if not resources:
            raise ProviderError("ComicWalker не вернул список новых тайтлов")
        details = _load_details(resources)
        items: list[dict[str, Any]] = []
        for resource, work in zip(resources, details):
            code = str(work.get("code") or resource.get("code") or "")
            if not code:
                continue
            title = clean_title(work.get("title") or resource.get("title"))
            if not title:
                continue
            authors = work.get("authors") or resource.get("authors") or []
            author_names: list[str] = []
            for author in authors:
                if isinstance(author, dict):
                    name = clean_title(author.get("name"))
                    if name and name not in author_names:
                        author_names.append(name)
            status_code = str(work.get("serializationStatus") or resource.get("serializationStatus") or "ongoing")
            status, status_name = STATUS_MAP.get(status_code, (status_code, "Выходит"))
            is_one_shot = bool(work.get("isOneShot")) or bool(resource.get("isOneShot"))
            kind = "one_shot" if is_one_shot else "manga"
            if is_one_shot:
                status_name = "Ваншот"
            next_text = clean_title(work.get("nextUpdateDateText"))
            next_date = parse_slash_date(next_text)
            first_episodes = work.get("firstEpisodes") or {}
            first_list = first_episodes.get("result") if isinstance(first_episodes, dict) else None
            aired_on = None
            if isinstance(first_list, list) and first_list:
                first = first_list[0]
                if isinstance(first, dict):
                    aired_on = date_part(first.get("updateDate"))
            labels = (work.get("internal") or {}).get("labelNames") or []
            label_name = clean_title((work.get("labelInfo") or {}).get("name"))
            publisher = label_name or (", ".join(str(x) for x in labels) if labels else None)
            items.append(
                make_item(
                    source="comicwalker",
                    source_name="ComicWalker",
                    external_id=code,
                    title=title,
                    url=f"{SITE_BASE}/detail/{code}",
                    cover_url=work.get("originalThumbnail") or work.get("thumbnail") or resource.get("originalThumbnail") or resource.get("thumbnail"),
                    description=strip_markup(work.get("summary")) or strip_markup(resource.get("catchCopy")),
                    genres=_genres_from_work(work),
                    kind=kind,
                    status=status,
                    status_name=status_name,
                    aired_on=aired_on,
                    publisher=publisher,
                    author=", ".join(author_names) or None,
                    next_update=next_text,
                    next_update_date=next_date,
                )
            )
        return items

    return CACHE.get_or_load("comicwalker:catalog", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    catalog = _load_catalog(refresh)
    names: set[str] = set()
    for item in catalog:
        names.update(item.get("genres") or [])
    return [{"id": name, "name": name} for name in sorted(names)]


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
    if feed != "new":
        raise ProviderError(f"Неизвестная лента ComicWalker: {feed}")
    catalog = _load_catalog(refresh)
    needle = query.casefold().strip()
    filtered: list[dict[str, Any]] = []
    for item in catalog:
        if genre and genre not in (item.get("genres") or []):
            continue
        if kind and item.get("kind") != kind:
            continue
        if day and item.get("day") != day:
            continue
        if needle:
            haystack = " ".join(
                filter(None, [item.get("title"), item.get("author"), item.get("description")])
            ).casefold()
            if needle not in haystack:
                continue
        filtered.append(item)
    sort_feed_items(filtered, sort, "newest")
    total = len(filtered)
    start = (page - 1) * limit
    items = filtered[start : start + limit]
    return {
        "items": items,
        "page": page,
        "limit": limit,
        "total": total,
        "has_more": start + len(items) < total,
    }
