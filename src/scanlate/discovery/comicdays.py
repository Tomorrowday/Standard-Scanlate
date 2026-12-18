from __future__ import annotations

import base64
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote, urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .common import (
    DAY_OPTIONS,
    DEFAULT_HEADERS,
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    fetch_parallel,
    get_text,
    make_item,
    parse_int,
    parse_slash_date,
    parse_weekday,
    strip_markup,
)

SITE_BASE = "https://comic-days.com"
SERIES_URL = f"{SITE_BASE}/series"
ONESHOT_URL = f"{SITE_BASE}/oneshot"
NEWCOMER_URL = f"{SITE_BASE}/newcomer"
RANKING_URL = f"{SITE_BASE}/ranking?name={quote('総合')}"
GRAPHQL_URL = f"{SITE_BASE}/graphql"

FEEDS = [
    {"id": "ranking", "name": "Рейтинг · 総合"},
    {"id": "ranking-original", "name": "Рейтинг · オリジナル"},
    {"id": "ranking-newcomer", "name": "Рейтинг · 新人・読切"},
    {"id": "new", "name": "Новые тайтлы"},
    {"id": "all", "name": "Все тайтлы"},
]
KINDS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
DAYS = [dict(item) for item in DAY_OPTIONS]
CACHE = TtlCache()
CATALOG_TTL = 900.0

_META_FIELDS = """
  title
  shortDescription
  authors { name }
  mainGenre { name }
  serialUpdateScheduleLabel
  firstEpisode { publishedAt permalink }
  latestEpisode { publishedAt }
  episodes(first: 1) { totalCount }
"""


def _url_key(url: str) -> str:
    return urlsplit(url).path.rstrip("/")


def _next_data(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    script = soup.find("script", id="__NEXT_DATA__")
    if script is None or not script.string:
        return {}
    try:
        payload = json.loads(script.string)
    except ValueError:
        return {}
    props = payload.get("props") if isinstance(payload, dict) else None
    page_props = props.get("pageProps") if isinstance(props, dict) else None
    return page_props if isinstance(page_props, dict) else {}


def _decode_series_id(node_id: Any) -> str | None:
    if not node_id:
        return None
    raw = str(node_id)
    for candidate in (raw, raw + "=" * (-len(raw) % 4)):
        try:
            decoded = base64.b64decode(candidate).decode("utf-8")
        except Exception:  # noqa: BLE001
            continue
        prefix, sep, value = decoded.rpartition(":")
        if sep and value.isdigit():
            return value
    match = raw.rsplit(":", 1)[-1]
    return match if match.isdigit() else None


def _thumbnail(template: Any) -> str | None:
    if not template:
        return None
    text = str(template)
    if "{width}" in text or "{height}" in text:
        return text.replace("{width}", "400").replace("{height}", "600")
    return text


def _node_cover(node: dict[str, Any]) -> str | None:
    return _thumbnail(node.get("thumbnailUriTemplate") or node.get("thumbnailUri"))


def _series_node(node: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(node, dict):
        return None
    series_id = _decode_series_id(node.get("id"))
    title = clean_title(node.get("title"))
    if not series_id or not title:
        return None
    first = node.get("firstEpisode") if isinstance(node.get("firstEpisode"), dict) else {}
    url = clean_title(first.get("permalink")) or f"{SITE_BASE}/series/{series_id}/first_episode"
    return {
        "id": series_id,
        "title": title,
        "url": url,
        "description": strip_markup(node.get("shortDescription")),
        "cover_url": _node_cover(node),
        "schedule": clean_title(node.get("serialUpdateScheduleLabel")),
    }


def _edges_nodes(connection: Any) -> list[dict[str, Any]]:
    if not isinstance(connection, dict):
        return []
    edges = connection.get("edges")
    if not isinstance(edges, list):
        return []
    nodes: list[dict[str, Any]] = []
    for edge in edges:
        if not isinstance(edge, dict):
            continue
        node = edge.get("node")
        parsed = _series_node(node) if isinstance(node, dict) else None
        if parsed is not None:
            nodes.append(parsed)
    return nodes


def _parse_ranking_page(html_text: str) -> dict[str, Any]:
    page_props = _next_data(html_text)
    data = page_props.get("data") if isinstance(page_props.get("data"), dict) else {}
    if not data:
        return {"panels": {}, "genres": {}, "series_genres": {}, "nodes_by_id": {}}

    panels: dict[str, list[dict[str, Any]]] = {}
    panels["ranking"] = _edges_nodes((data.get("all") or {}).get("series"))
    panels["ranking-original"] = _edges_nodes(
        (data.get("originalSeriesRanking") or {}).get("series")
    )
    panels["ranking-newcomer"] = _edges_nodes(
        (data.get("oneshotAndNewcomer") or data.get("oneshotAndNewcomerRanking") or {}).get("series")
    )

    genre_lists: dict[str, list[dict[str, Any]]] = {}
    series_genres: dict[str, set[str]] = {}
    raw_genres = data.get("genres") or data.get("genreRankings") or []
    for genre in raw_genres:
        if not isinstance(genre, dict):
            continue
        name = clean_title(genre.get("name"))
        if not name:
            continue
        nodes = _edges_nodes(genre.get("series"))
        genre_lists[name] = nodes
        for node in nodes:
            series_genres.setdefault(node["id"], set()).add(name)

    nodes_by_id: dict[str, dict[str, Any]] = {}
    for nodes in list(panels.values()) + list(genre_lists.values()):
        for node in nodes:
            nodes_by_id.setdefault(node["id"], node)

    return {
        "panels": panels,
        "genres": genre_lists,
        "series_genres": series_genres,
        "nodes_by_id": nodes_by_id,
    }


def _load_rankings(refresh: bool = False) -> dict[str, Any]:
    def loader() -> dict[str, Any]:
        html_text = get_text(RANKING_URL, referer=SITE_BASE + "/")
        parsed = _parse_ranking_page(html_text)
        if not parsed.get("panels"):
            raise ProviderError("Comic DAYS: не удалось разобрать страницу рейтинга")
        return parsed

    return CACHE.get_or_load("comicdays:rankings", CATALOG_TTL, refresh, loader)


def _parse_series_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for section in soup.select("section.daily"):
        day = clean_title(section.get("id"))
        for li in section.select("li.daily-series-item[data-series-id]"):
            series_id = str(li.get("data-series-id") or "").strip()
            if not series_id or series_id in seen:
                continue
            title_el = li.select_one(".daily-series-title") or li.select_one("h4")
            title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
            if not title:
                continue
            seen.add(series_id)
            author_el = li.select_one(".daily-series-author")
            tagline_el = li.select_one(".daily-series-tagline")
            image_el = li.select_one("img")
            cover = None
            if image_el is not None:
                cover = image_el.get("data-src") or image_el.get("src")
                if cover and "spacer" in str(cover):
                    cover = None
            links = [
                urljoin(SITE_BASE, str(a.get("href")))
                for a in li.select('.daily-series-episode-link-list a[href*="/episode/"]')
            ]
            cards.append(
                {
                    "id": series_id,
                    "title": title,
                    "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                    "description": strip_markup(tagline_el.get_text(" ", strip=True) if tagline_el else None),
                    "cover_url": str(cover) if cover else None,
                    "day": day if day in {item["id"] for item in DAY_OPTIONS} else parse_weekday(day),
                    "first_episode_url": links[0] if links else None,
                }
            )
    return cards


def _parse_yomikiri_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.select('a.yomikiri-link[href*="/episode/"]'):
        href = urljoin(SITE_BASE, str(anchor.get("href")))
        key = _url_key(href)
        if key in seen:
            continue
        title_el = anchor.select_one(".yomikiri-link-title h4") or anchor.select_one("h4")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        seen.add(key)
        author_el = anchor.select_one(".yomikiri-link-title h5") or anchor.select_one("h5")
        date_el = anchor.select_one(".yomikiri-label-date")
        date = parse_slash_date(date_el.get_text(" ", strip=True)) if date_el else None
        image_el = anchor.select_one("img")
        cover = None
        if image_el is not None:
            cover = image_el.get("data-src") or image_el.get("src")
            if cover and "spacer" in str(cover):
                cover = None
        magazine_el = anchor.select_one(".yomikiri-read-link span")
        magazine = clean_title(magazine_el.get_text(" ", strip=True)) if magazine_el else None
        cards.append(
            {
                "id": key.rsplit("/", 1)[-1],
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                "date": date,
                "cover_url": str(cover) if cover else None,
                "publisher": magazine or "コミックDAYS",
                "url": href,
            }
        )
    return cards


def _fetch_graphql_meta(ids: list[str], *, workers: int = 12, batch_size: int = 50) -> dict[str, dict[str, Any]]:
    unique_ids = [str(item) for item in dict.fromkeys(ids) if str(item).isdigit()]
    if not unique_ids:
        return {}
    batches = [unique_ids[i : i + batch_size] for i in range(0, len(unique_ids), batch_size)]
    headers = dict(DEFAULT_HEADERS)
    headers.update(
        {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": SITE_BASE,
            "Referer": SITE_BASE + "/",
        }
    )

    def load_batch(batch: list[str]) -> dict[str, dict[str, Any]]:
        lines = [
            f'  s{index}: series(databaseId: "{series_id}") {{ databaseId {_META_FIELDS} }}'
            for index, series_id in enumerate(batch)
        ]
        query = "query {\n" + "\n".join(lines) + "\n}"
        try:
            with httpx.Client(headers=headers, timeout=45.0) as client:
                response = client.post(GRAPHQL_URL, json={"query": query})
            if response.status_code != 200:
                return {}
            payload = response.json()
        except (httpx.HTTPError, ValueError):
            return {}
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return {}
        result: dict[str, dict[str, Any]] = {}
        for value in data.values():
            if not isinstance(value, dict):
                continue
            series_id = str(value.get("databaseId") or "")
            if series_id:
                result[series_id] = value
        return result

    result: dict[str, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batches)))) as executor:
        for chunk in executor.map(load_batch, batches):
            result.update(chunk)
    return result


def _authors_text(meta: dict[str, Any]) -> str | None:
    authors = meta.get("authors")
    if not isinstance(authors, list):
        return None
    names = []
    for author in authors:
        if isinstance(author, dict):
            name = clean_title(author.get("name"))
            if name and name not in names:
                names.append(name)
    return ", ".join(names) or None


def _meta_dates(meta: dict[str, Any]) -> tuple[str | None, str | None, int | None]:
    first = meta.get("firstEpisode") if isinstance(meta.get("firstEpisode"), dict) else {}
    latest = meta.get("latestEpisode") if isinstance(meta.get("latestEpisode"), dict) else {}
    episodes = meta.get("episodes") if isinstance(meta.get("episodes"), dict) else {}
    aired_on = date_part(first.get("publishedAt"))
    updated_at = date_part(latest.get("publishedAt"))
    chapters = parse_int(episodes.get("totalCount"))
    return aired_on, updated_at, chapters


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        try:
            rankings = _load_rankings(refresh)
        except ProviderError:
            rankings = {"panels": {}, "genres": {}, "series_genres": {}, "nodes_by_id": {}}

        pages = fetch_parallel(
            [SERIES_URL, ONESHOT_URL, NEWCOMER_URL],
            referer=SITE_BASE + "/",
            workers=3,
        )
        series_html, oneshot_html, newcomer_html = (pages + [None, None, None])[:3]
        ongoing_cards = _parse_series_page(series_html) if series_html else []
        oneshot_cards = _parse_yomikiri_page(oneshot_html) if oneshot_html else []
        newcomer_cards = _parse_yomikiri_page(newcomer_html) if newcomer_html else []
        if not ongoing_cards and not oneshot_cards and not newcomer_cards:
            raise ProviderError("Comic DAYS: не удалось получить список тайтлов")

        nodes_by_id: dict[str, dict[str, Any]] = rankings.get("nodes_by_id") or {}
        series_genres: dict[str, set[str]] = rankings.get("series_genres") or {}
        short_cards = oneshot_cards + newcomer_cards
        short_urls = {_url_key(card["url"]) for card in short_cards}
        node_by_url = {_url_key(node["url"]): node for node in nodes_by_id.values() if node.get("url")}

        meta_ids = {card["id"] for card in ongoing_cards}
        for series_id, node in nodes_by_id.items():
            if node.get("url") and _url_key(node["url"]) in short_urls:
                continue
            meta_ids.add(series_id)
        meta_by_id = _fetch_graphql_meta(sorted(meta_ids))

        items: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        seen_ids: set[str] = set()

        for card in ongoing_cards:
            series_id = card["id"]
            meta = meta_by_id.get(series_id) or {}
            title = clean_title(meta.get("title")) or card["title"]
            aired_on, updated_at, chapters = _meta_dates(meta)
            genres = set(series_genres.get(series_id) or set())
            main_genre = meta.get("mainGenre") if isinstance(meta.get("mainGenre"), dict) else {}
            genre_name = clean_title(main_genre.get("name"))
            if genre_name:
                genres.add(genre_name)
            first = meta.get("firstEpisode") if isinstance(meta.get("firstEpisode"), dict) else {}
            url = clean_title(first.get("permalink")) or card.get("first_episode_url") or f"{SITE_BASE}/series/{series_id}/first_episode"
            day = card.get("day") or parse_weekday(meta.get("serialUpdateScheduleLabel"))
            items.append(
                make_item(
                    source="comicdays",
                    source_name="Comic DAYS",
                    external_id=series_id,
                    title=title,
                    url=url,
                    cover_url=card.get("cover_url"),
                    description=clean_title(meta.get("shortDescription")) or card.get("description"),
                    genres=sorted(genres),
                    kind="manga",
                    status="ongoing",
                    status_name="Выходит",
                    aired_on=aired_on,
                    updated_at=updated_at,
                    chapters=chapters,
                    publisher="コミックDAYS",
                    author=_authors_text(meta) or card.get("author"),
                    day=day,
                )
            )
            seen_ids.add(series_id)
            seen_urls.add(_url_key(url))

        for card in short_cards:
            key = _url_key(card["url"])
            if key in seen_urls:
                continue
            node = node_by_url.get(key)
            series_id = node["id"] if node else None
            meta = meta_by_id.get(series_id) if series_id else {}
            meta = meta or {}
            genres = set(series_genres.get(series_id) or set()) if series_id else set()
            main_genre = meta.get("mainGenre") if isinstance(meta.get("mainGenre"), dict) else {}
            genre_name = clean_title(main_genre.get("name"))
            if genre_name:
                genres.add(genre_name)
            date = card.get("date")
            items.append(
                make_item(
                    source="comicdays",
                    source_name="Comic DAYS",
                    external_id=card["id"],
                    title=card["title"],
                    url=card["url"],
                    cover_url=card.get("cover_url") or (node.get("cover_url") if node else None),
                    description=(node.get("description") if node else None) or clean_title(meta.get("shortDescription")),
                    genres=sorted(genres),
                    kind="one_shot",
                    status="ongoing",
                    status_name="Ваншот",
                    aired_on=date,
                    updated_at=date,
                    chapters=1,
                    publisher=card.get("publisher") or "コミックDAYS",
                    author=card.get("author") or _authors_text(meta),
                )
            )
            seen_urls.add(key)

        for series_id, node in nodes_by_id.items():
            node_key = _url_key(node["url"])
            if series_id in seen_ids or node_key in seen_urls:
                continue
            meta = meta_by_id.get(series_id) or {}
            aired_on, updated_at, chapters = _meta_dates(meta)
            genres = set(series_genres.get(series_id) or set())
            main_genre = meta.get("mainGenre") if isinstance(meta.get("mainGenre"), dict) else {}
            genre_name = clean_title(main_genre.get("name"))
            if genre_name:
                genres.add(genre_name)
            first = meta.get("firstEpisode") if isinstance(meta.get("firstEpisode"), dict) else {}
            url = clean_title(first.get("permalink")) or node["url"]
            newcomer_ids = {entry["id"] for entry in (rankings.get("panels") or {}).get("ranking-newcomer", [])}
            is_one_shot = series_id in newcomer_ids or meta.get("serialUpdateScheduleLabel") is None and chapters == 1
            items.append(
                make_item(
                    source="comicdays",
                    source_name="Comic DAYS",
                    external_id=series_id,
                    title=node["title"],
                    url=url,
                    cover_url=node.get("cover_url"),
                    description=node.get("description") or clean_title(meta.get("shortDescription")),
                    genres=sorted(genres),
                    kind="one_shot" if is_one_shot else "manga",
                    status="ongoing",
                    status_name="Ваншот" if is_one_shot else "Выходит",
                    aired_on=aired_on,
                    updated_at=updated_at,
                    chapters=chapters,
                    publisher="コミックDAYS",
                    author=_authors_text(meta),
                    day=parse_weekday(node.get("schedule") or meta.get("serialUpdateScheduleLabel")),
                )
            )
            seen_urls.add(node_key)

        rank_by_id: dict[str, int] = {}
        rank_by_url: dict[str, int] = {}
        for index, node in enumerate((rankings.get("panels") or {}).get("ranking", []), start=1):
            rank_by_id[node["id"]] = index
            rank_by_url[_url_key(node["url"])] = index
        for item in items:
            item["rank"] = rank_by_id.get(item["external_id"]) or rank_by_url.get(_url_key(item["url"]))
        return items

    return CACHE.get_or_load("comicdays:catalog", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        names: set[str] = set()
        try:
            rankings = _load_rankings(refresh)
            names.update((rankings.get("genres") or {}).keys())
        except ProviderError:
            pass
        if not names:
            catalog = _load_catalog(refresh)
            for item in catalog:
                names.update(item.get("genres") or [])
        return [{"id": name, "name": name} for name in sorted(names)]

    return CACHE.get_or_load("comicdays:genres", 24 * 60 * 60.0, refresh, loader)


def _haystack(item: dict[str, Any]) -> str:
    return " ".join(
        filter(None, [item.get("title"), item.get("author"), item.get("description")])
    ).casefold()


def _sort_items(items: list[dict[str, Any]], sort: str, default: str) -> None:
    mode = sort or default
    if mode == "ranking":
        items.sort(
            key=lambda item: (
                item.get("rank") is None,
                item.get("rank") if item.get("rank") is not None else 10**9,
                str(item.get("title") or ""),
            )
        )
    elif mode == "newest":
        items.sort(
            key=lambda item: (item.get("aired_on") or "", item.get("updated_at") or "", item.get("title") or ""),
            reverse=True,
        )
    else:
        items.sort(
            key=lambda item: (item.get("updated_at") or "", item.get("aired_on") or "", item.get("title") or ""),
            reverse=True,
        )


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
    feed_names = {item["id"]: item["name"] for item in FEEDS}
    if feed not in feed_names:
        raise ProviderError(f"Неизвестная лента Comic DAYS: {feed}")

    catalog = _load_catalog(refresh)
    by_id = {item["external_id"]: item for item in catalog}
    by_url = {_url_key(item["url"]): item for item in catalog}

    if feed.startswith("ranking"):
        rankings = _load_rankings(refresh)
        nodes = (rankings.get("panels") or {}).get(feed)
        if not nodes:
            raise ProviderError(f"Comic DAYS: не найдена вкладка рейтинга {feed}")
        items: list[dict[str, Any]] = []
        for index, node in enumerate(nodes, start=1):
            base = by_id.get(node["id"]) or by_url.get(_url_key(node["url"]))
            if base is None:
                continue
            item = copy.deepcopy(base)
            item["rank"] = index
            items.append(item)
        default_sort = "ranking"
    else:
        items = copy.deepcopy(catalog)
        default_sort = "newest" if feed == "new" else "latest"

    needle = query.casefold().strip()
    filtered: list[dict[str, Any]] = []
    for item in items:
        if genre and genre not in (item.get("genres") or []):
            continue
        if kind and item.get("kind") != kind:
            continue
        if day and item.get("day") != day:
            continue
        if needle and needle not in _haystack(item):
            continue
        filtered.append(item)

    effective_sort = (sort or "").strip().lower()
    _sort_items(filtered, effective_sort, default_sort)
    total = len(filtered)
    start = (page - 1) * limit
    page_items = filtered[start : start + limit]
    return {
        "items": page_items,
        "page": page,
        "limit": limit,
        "total": total,
        "has_more": start + len(page_items) < total,
    }
