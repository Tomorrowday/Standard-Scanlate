from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx

from .common import (
    DEFAULT_HEADERS,
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    find_nested,
    get_text,
    make_item,
    parse_int,
    parse_month_day,
    parse_nuxt_data,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://pocket.shonenmagazine.com"
SERIES_URL = f"{SITE_BASE}/series"
API_BASE = "https://api.pocket.shonenmagazine.com"
FEEDS = [{"id": "new", "name": "Новые тайтлы"}]
KINDS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
CACHE = TtlCache()
CATALOG_TTL = 900.0
API_BATCH_SIZE = 200


def _collect_episode_dates(value: Any, out: list[str], depth: int = 0) -> None:
    if depth > 30:
        return
    if isinstance(value, dict):
        start = value.get("start_time")
        if start:
            parsed = date_part(start)
            if parsed:
                out.append(parsed)
        for item in value.values():
            _collect_episode_dates(item, out, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _collect_episode_dates(item, out, depth + 1)


def _series_page_data(html_text: str) -> tuple[list[dict[str, Any]], dict[str, str]]:
    root = parse_nuxt_data(html_text)
    if root is None:
        raise ProviderError("Magazine Pocket: не удалось разобрать данные страницы серий")
    data = root.get("data") if isinstance(root, dict) else None
    queries = list(data.values()) if isinstance(data, dict) else []

    genre_map: dict[str, str] = {}
    titles: list[dict[str, Any]] = []
    for query in queries:
        if not isinstance(query, dict):
            continue
        genre_list = query.get("genre_list")
        if isinstance(genre_list, list):
            for genre in genre_list:
                if not isinstance(genre, dict):
                    continue
                gid = genre.get("genre_id")
                name = clean_title(genre.get("genre_name"))
                if gid is not None and name:
                    genre_map[str(gid)] = name
        title_list = query.get("title_list")
        if isinstance(title_list, list) and len(title_list) > len(titles):
            titles = [item for item in title_list if isinstance(item, dict) and item.get("title_id") is not None]
    if not titles:
        raise ProviderError("Magazine Pocket: на странице не найден список тайтлов")
    return titles, genre_map


def _parse_title_detail(html_text: str) -> dict[str, Any]:
    root = parse_nuxt_data(html_text)
    if root is None:
        return {}
    title_data = find_nested(
        root,
        lambda value: isinstance(value, dict) and "genre_id_list" in value and "title_name" in value,
    )
    if not isinstance(title_data, dict):
        return {}
    dates: list[str] = []
    _collect_episode_dates(root, dates)
    return {
        "title_data": title_data,
        "aired_on": min(dates) if dates else None,
    }


def _service_hash(params: dict[str, Any]) -> str:
    """Подпись запроса к API сайта (x-manga-hash)."""

    def digest(key: Any, value: Any) -> str:
        key_hash = hashlib.sha256(str(key).encode("utf-8")).hexdigest()
        value_hash = hashlib.sha512(str(value).encode("utf-8")).hexdigest()
        return f"{key_hash}_{value_hash}"

    pairs = [digest(key, value) for key, value in sorted(params.items())]
    payload = hashlib.sha256(",".join(pairs).encode("utf-8")).hexdigest()
    return hashlib.sha512((payload + digest("", "")).encode("utf-8")).hexdigest()


def _api_request(
    method: str,
    path: str,
    params: dict[str, Any],
    *,
    client_id: bool = False,
) -> dict[str, Any]:
    headers = dict(DEFAULT_HEADERS)
    headers.update(
        {
            "x-manga-hash": _service_hash(params),
            "x-manga-is-crawler": "false",
            "x-manga-platform": "3",
            "Origin": SITE_BASE,
            "Referer": SITE_BASE + "/",
        }
    )
    if client_id:
        headers["x-manga-client-id"] = "0"
    url = API_BASE + path
    try:
        with httpx.Client(headers=headers, timeout=60.0, follow_redirects=True) as client:
            if method == "POST":
                response = client.post(url, data=params)
            else:
                response = client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise ProviderError(f"API Magazine Pocket недоступен: {exc}") from exc
    if response.status_code != 200:
        raise ProviderError(f"API Magazine Pocket вернул HTTP {response.status_code}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise ProviderError("API Magazine Pocket вернул не JSON") from exc
    if not isinstance(payload, dict) or payload.get("status") != "success":
        message = payload.get("error_message") if isinstance(payload, dict) else None
        raise ProviderError(f"API Magazine Pocket вернул ошибку: {message or 'неизвестная ошибка'}")
    return payload


def _fetch_title_details(title_ids: list[int]) -> dict[int, dict[str, Any]]:
    batches = [title_ids[start : start + API_BATCH_SIZE] for start in range(0, len(title_ids), API_BATCH_SIZE)]

    def load(batch: list[int]) -> dict[str, Any]:
        return _api_request(
            "GET",
            "/title/list",
            {"title_id_list": ",".join(str(title_id) for title_id in batch)},
        )

    with ThreadPoolExecutor(max_workers=max(1, min(4, len(batches)))) as executor:
        payloads = list(executor.map(load, batches))
    details: dict[int, dict[str, Any]] = {}
    for payload in payloads:
        for title in payload.get("title_list") or []:
            if not isinstance(title, dict):
                continue
            title_id = parse_int(title.get("title_id"))
            if title_id is not None:
                details[title_id] = title
    return details


def _fetch_episode_dates(episode_pairs: list[tuple[int, int]]) -> dict[int, str]:
    batches = [
        episode_pairs[start : start + API_BATCH_SIZE]
        for start in range(0, len(episode_pairs), API_BATCH_SIZE)
    ]

    def load(batch: list[tuple[int, int]]) -> dict[str, Any]:
        return _api_request(
            "POST",
            "/episode/list",
            {"episode_id_list": ",".join(str(episode_id) for _, episode_id in batch)},
            client_id=True,
        )

    with ThreadPoolExecutor(max_workers=max(1, min(4, len(batches)))) as executor:
        payloads = list(executor.map(load, batches))
    dates: dict[int, str] = {}
    for payload in payloads:
        for episode in payload.get("episode_list") or []:
            if not isinstance(episode, dict):
                continue
            title_id = parse_int(episode.get("title_id"))
            aired_on = date_part(episode.get("start_time"))
            if title_id is None or aired_on is None:
                continue
            existing = dates.get(title_id)
            if existing is None or aired_on < existing:
                dates[title_id] = aired_on
    return dates


def _first_episode_id(raw: dict[str, Any], detail: dict[str, Any]) -> int | None:
    for source in (detail, raw):
        episode_id = parse_int(source.get("first_episode_id"))
        if episode_id is not None:
            return episode_id
        episode_list = source.get("episode_id_list")
        if isinstance(episode_list, list):
            for item in episode_list:
                parsed = parse_int(item)
                if parsed is not None:
                    return parsed
    return None


def _build_item(
    raw: dict[str, Any],
    detail: dict[str, Any],
    genre_map: dict[str, str],
    aired_on: str | None,
) -> dict[str, Any] | None:
    title_id = parse_int(detail.get("title_id")) or parse_int(raw.get("title_id"))
    if title_id is None:
        return None
    padded = f"{title_id:05d}"
    title = clean_title(detail.get("title_name") or raw.get("title_name"))
    if not title:
        return None
    genre_ids = detail.get("genre_id_list") or []
    if not isinstance(genre_ids, list):
        genre_ids = []
    if not genre_ids:
        category = detail.get("magazine_category")
        if category is None:
            category = raw.get("magazine_category")
        if category is not None:
            genre_ids = [category]
    genres: list[str] = []
    for genre_id in genre_ids:
        name = genre_map.get(str(genre_id))
        if name and name not in genres:
            genres.append(name)
    is_one_shot = "読切" in genres
    next_text = clean_title(detail.get("next_updated_text")) or clean_title(raw.get("next_updated_text"))
    authors = detail.get("author_list") or raw.get("author_list") or []
    return make_item(
        source="pocket",
        source_name="Magazine Pocket",
        external_id=padded,
        title=title,
        url=f"{SITE_BASE}/title/{padded}",
        cover_url=detail.get("thumbnail_rect_image_url") or raw.get("thumbnail_rect_image_url"),
        description=strip_markup(
            detail.get("introduction_text")
            or raw.get("short_introduction_text")
            or detail.get("short_introduction_text")
        ),
        genres=genres,
        kind="one_shot" if is_one_shot else "manga",
        status="ongoing",
        status_name="Ваншот" if is_one_shot else "Выходит",
        aired_on=aired_on,
        updated_at=date_part(detail.get("episode_paid_updated") or detail.get("episode_free_updated")),
        chapters=parse_int(detail.get("total_episode_count")),
        publisher="マガポケ",
        author=clean_title(detail.get("author_text"))
        or ", ".join(str(author) for author in authors if author),
        next_update=next_text,
        next_update_date=parse_month_day(next_text),
    )


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(SERIES_URL, referer=SITE_BASE + "/")
        titles, genre_map = _series_page_data(html_text)

        raw_by_id: dict[int, dict[str, Any]] = {}
        title_ids: list[int] = []
        for raw in titles:
            title_id = parse_int(raw.get("title_id"))
            if title_id is None or title_id in raw_by_id:
                continue
            raw_by_id[title_id] = raw
            title_ids.append(title_id)

        episode_pairs: list[tuple[int, int]] = []
        for title_id in title_ids:
            episode_id = _first_episode_id(raw_by_id[title_id], {})
            if episode_id is not None:
                episode_pairs.append((title_id, episode_id))

        with ThreadPoolExecutor(max_workers=2) as executor:
            details_future = executor.submit(_fetch_title_details, title_ids)
            episodes_future = executor.submit(_fetch_episode_dates, episode_pairs) if episode_pairs else None
            try:
                details = details_future.result()
            except ProviderError:
                details = {}
            try:
                aired_dates = episodes_future.result() if episodes_future is not None else {}
            except ProviderError:
                aired_dates = {}

        items: list[dict[str, Any]] = []
        for title_id in title_ids:
            item = _build_item(
                raw_by_id[title_id],
                details.get(title_id) or {},
                genre_map,
                aired_dates.get(title_id),
            )
            if item is not None:
                items.append(item)
        return items

    return CACHE.get_or_load("pocket:catalog", CATALOG_TTL, refresh, loader)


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
        raise ProviderError(f"Неизвестная лента Magazine Pocket: {feed}")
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
