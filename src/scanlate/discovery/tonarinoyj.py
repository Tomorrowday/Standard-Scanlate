from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from .common import (
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    fetch_parallel,
    get_text,
    make_item,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://tonarinoyj.jp"
SERIES_URL = f"{SITE_BASE}/series"
ONESHOT_URL = f"{SITE_BASE}/series/oneshot"
HOME_URL = f"{SITE_BASE}/"

FEEDS = [
    {"id": "new", "name": "Новые тайтлы"},
    {"id": "ranking", "name": "Рейтинг"},
    {"id": "all", "name": "Все тайтлы"},
    {"id": "one_shot", "name": "Ваншоты"},
    {"id": "finished", "name": "Завершённые"},
]
KINDS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
CACHE = TtlCache()
CATALOG_TTL = 900.0

_JST = timezone(timedelta(hours=9))
_EPISODE_ID_RE = re.compile(r"/episode/(\d+)")
_SERIES_ID_RE = re.compile(r"series-(\d+)")
_THUMBNAIL_ID_RE = re.compile(r"/(?:series-thumbnail|series-sub-thumbnail[^/]*)/(\d+)-")
_BACKGROUND_URL_RE = re.compile(r"background-image\s*:\s*url\((['\"]?)(.*?)\1\)", re.I)


def _url_key(url: str) -> str:
    return urlsplit(url).path.rstrip("/")


def _episode_id(url: str) -> str | None:
    match = _EPISODE_ID_RE.search(urlsplit(url).path)
    return match.group(1) if match else None


def _image_url(element: Any) -> str | None:
    if element is None:
        return None
    for key in ("data-src", "data-original", "src"):
        value = element.get(key)
        if value and "spacer" not in str(value):
            text = str(value)
            if "{width}" in text or "{height}" in text:
                text = text.replace("{width}", "400").replace("{height}", "600")
            return text
    return None


def _jst_date(value: Any) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return date_part(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(_JST).date().isoformat()


def _parse_series_page(html_text: str, *, kind: str = "manga") -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for li in soup.select("li.subpage-table-list-item"):
        anchor = li.select_one("a[href*='/episode/']") or li.select_one("a[href]")
        href = str(anchor.get("href") or "") if anchor is not None else ""
        if not href:
            continue
        url = urljoin(SITE_BASE + "/", href)
        key = _url_key(url)
        if key in seen:
            continue
        title_el = li.select_one(".title") or li.select_one("h4")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        seen.add(key)

        author_el = li.select_one(".author")
        desc_el = li.select_one(".description")
        cover_url = _image_url(li.select_one("img"))

        raw_id = str(li.get("id") or "")
        id_match = _SERIES_ID_RE.fullmatch(raw_id)
        thumb_match = _THUMBNAIL_ID_RE.search(cover_url or "")
        series_id = (
            (id_match.group(1) if id_match else None)
            or (thumb_match.group(1) if thumb_match else None)
            or _episode_id(url)
            or key
        )

        latest_el = li.select_one(".link-latest a[href]") or li.select_one(
            ".episode-link-container a[href]"
        )
        latest_href = str(latest_el.get("href") or "") if latest_el is not None else ""
        latest_url = urljoin(SITE_BASE + "/", latest_href) if latest_href else url

        status = "ongoing"
        status_name = "Ваншот" if kind == "one_shot" else "Выходит"
        if kind != "one_shot":
            heading = li.find_previous("h2")
            heading_text = heading.get_text(" ", strip=True) if heading is not None else ""
            if "完結" in heading_text:
                status = "completed"
                status_name = "Завершён"

        cards.append(
            {
                "id": series_id,
                "url": url,
                "latest_url": latest_url,
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True))
                if author_el is not None
                else None,
                "description": strip_markup(
                    desc_el.get_text(" ", strip=True) if desc_el is not None else None
                ),
                "cover_url": cover_url,
                "kind": kind,
                "status": status,
                "status_name": status_name,
            }
        )
    return cards


def _parse_episode_detail(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    detail: dict[str, Any] = {}
    script = soup.find("script", id="episode-json")
    if script is not None:
        raw = script.get("data-value") or script.string or ""
        payload: Any = {}
        if raw:
            try:
                payload = json.loads(raw)
            except ValueError:
                payload = {}
        readable = payload.get("readableProduct") if isinstance(payload, dict) else None
        if isinstance(readable, dict):
            series = readable.get("series") if isinstance(readable.get("series"), dict) else {}
            series_id = str(series.get("id") or "").strip()
            if series_id:
                detail["series_id"] = series_id
            detail["series_title"] = clean_title(series.get("title"))
            detail["aired_on"] = _jst_date(readable.get("publishedAt"))

    if not detail.get("series_id"):
        holder = soup.find(attrs={"data-gtm-data-layer": True})
        raw_gtm = holder.get("data-gtm-data-layer") if holder is not None else None
        if raw_gtm:
            try:
                gtm = json.loads(raw_gtm)
            except ValueError:
                gtm = {}
            episode = gtm.get("episode") if isinstance(gtm, dict) else None
            if isinstance(episode, dict):
                series_id = str(episode.get("series_id") or "").strip()
                if series_id:
                    detail["series_id"] = series_id
                if not detail.get("series_title"):
                    detail["series_title"] = clean_title(episode.get("series_title"))

    cover = soup.select_one('meta[property="og:image"]')
    if cover is not None and cover.get("content"):
        detail["cover_url"] = str(cover.get("content"))

    desc_meta = soup.select_one('meta[property="og:description"]') or soup.select_one(
        'meta[name="description"]'
    )
    if desc_meta is not None and desc_meta.get("content"):
        raw_desc = str(desc_meta.get("content"))
        schedule_match = re.match(r"^\s*[<＜]([^>＞]+)[>＞]\s*", raw_desc)
        if schedule_match:
            detail["schedule"] = clean_title(schedule_match.group(1))
            raw_desc = raw_desc[schedule_match.end() :]
        detail["description"] = strip_markup(raw_desc)
    return detail


def _load_details(urls: list[str]) -> dict[str, dict[str, Any]]:
    unique: list[str] = []
    keys: list[str] = []
    seen: set[str] = set()
    for url in urls:
        key = _url_key(url)
        if key in seen:
            continue
        seen.add(key)
        unique.append(url)
        keys.append(key)
    if not unique:
        return {}
    pages = fetch_parallel(unique, referer=SITE_BASE + "/", workers=16)
    details: dict[str, dict[str, Any]] = {}
    for key, page_html in zip(keys, pages):
        if page_html:
            detail = _parse_episode_detail(page_html)
            if detail:
                details[key] = detail
    return details


def _make_series_item(card: dict[str, Any], first: dict[str, Any], latest: dict[str, Any]) -> dict[str, Any]:
    external_id = str(first.get("series_id") or card["id"])
    aired_on = first.get("aired_on")
    updated_at = latest.get("aired_on") or aired_on
    return make_item(
        source="tonarinoyj",
        source_name="Tonari no Young Jump",
        external_id=external_id,
        title=str(card["title"]),
        url=str(card["url"]),
        cover_url=first.get("cover_url") or card.get("cover_url"),
        description=first.get("description") or card.get("description"),
        genres=[],
        kind=str(card.get("kind") or "manga"),
        status=str(card.get("status") or "ongoing"),
        status_name=str(card.get("status_name") or "Выходит"),
        aired_on=aired_on,
        updated_at=updated_at,
        publisher="となりのヤングジャンプ",
        author=card.get("author"),
        chapters=1 if card.get("kind") == "one_shot" else None,
    )


def _load_series(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(SERIES_URL, referer=SITE_BASE + "/")
        cards = _parse_series_page(html_text, kind="manga")
        if not cards:
            raise ProviderError("Tonari no Young Jump: не удалось получить список тайтлов")

        detail_urls: list[str] = []
        for card in cards:
            if card.get("status") == "completed":
                continue
            detail_urls.append(str(card["url"]))
            latest_url = str(card.get("latest_url") or "")
            if latest_url and latest_url != card["url"]:
                detail_urls.append(latest_url)
        details = _load_details(detail_urls)

        items: list[dict[str, Any]] = []
        for card in cards:
            first = details.get(_url_key(str(card["url"]))) or {}
            latest_url = str(card.get("latest_url") or card["url"])
            latest = details.get(_url_key(latest_url)) or first
            items.append(_make_series_item(card, first, latest))
        return items

    return CACHE.get_or_load("tonarinoyj:series", CATALOG_TTL, refresh, loader)


def _load_oneshots(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(ONESHOT_URL, referer=SITE_BASE + "/")
        cards = _parse_series_page(html_text, kind="one_shot")
        if not cards:
            raise ProviderError("Tonari no Young Jump: не удалось получить список ваншотов")
        return [_make_series_item(card, {}, {}) for card in cards]

    return CACHE.get_or_load("tonarinoyj:oneshots", CATALOG_TTL, refresh, loader)


def _parse_ranking_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.select(".koma-stream-ranking-list-block a[href*='/episode/']"):
        href = str(anchor.get("href") or "")
        if not href:
            continue
        url = urljoin(SITE_BASE + "/", href)
        key = _url_key(url)
        if key in seen:
            continue
        title_el = anchor.select_one("span")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el is not None else None
        if not title:
            title = clean_title(anchor.get("title"))
        if not title:
            continue
        seen.add(key)
        cover_url = None
        style = str(anchor.get("style") or "")
        style_match = _BACKGROUND_URL_RE.search(style)
        if style_match:
            cover_url = style_match.group(2).strip()
        else:
            cover_url = _image_url(anchor.select_one("img"))
        entries.append(
            {
                "id": _episode_id(url) or key,
                "url": url,
                "title": title,
                "cover_url": cover_url,
                "rank": len(entries) + 1,
            }
        )
    return entries


def _load_ranking(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(HOME_URL, referer=SITE_BASE + "/")
        entries = _parse_ranking_page(html_text)
        if not entries:
            raise ProviderError("Tonari no Young Jump: не удалось разобрать рейтинг на главной")
        return entries

    return CACHE.get_or_load("tonarinoyj:ranking", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    # На Tonari no Young Jump жанры в карточках и списках не публикуются.
    return []


def _haystack(item: dict[str, Any]) -> str:
    return " ".join(
        filter(None, [item.get("title"), item.get("author"), item.get("description")])
    ).casefold()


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
        raise ProviderError(f"Неизвестная лента Tonari no Young Jump: {feed}")

    if feed == "ranking":
        ranking = _load_ranking(refresh)
        catalog = _load_series(refresh)
        by_title = {str(item.get("title") or "").casefold(): item for item in catalog}
        items: list[dict[str, Any]] = []
        for entry in ranking:
            base = by_title.get(str(entry.get("title") or "").casefold())
            if base is not None:
                item = copy.deepcopy(base)
            else:
                item = make_item(
                    source="tonarinoyj",
                    source_name="Tonari no Young Jump",
                    external_id=str(entry["id"]),
                    title=str(entry["title"]),
                    url=str(entry["url"]),
                    cover_url=entry.get("cover_url"),
                    genres=[],
                    kind="manga",
                    status="ongoing",
                    status_name="Выходит",
                    publisher="となりのヤングジャンプ",
                )
            item["rank"] = entry["rank"]
            items.append(item)
        default_sort = "ranking"
    elif feed == "one_shot":
        items = copy.deepcopy(_load_oneshots(refresh))
        default_sort = "latest"
    elif feed == "finished":
        items = [
            item for item in copy.deepcopy(_load_series(refresh)) if item.get("status") == "completed"
        ]
        default_sort = "latest"
    elif feed == "new":
        items = [
            item for item in copy.deepcopy(_load_series(refresh)) if item.get("status") != "completed"
        ]
        default_sort = "newest"
    else:
        items = copy.deepcopy(_load_series(refresh))
        default_sort = "latest"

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

    # У ваншотов и завершённых серий на сайте нет дат в карточках — сохраняем порядок страницы.
    if feed not in ("one_shot", "finished"):
        sort_feed_items(filtered, sort, default_sort)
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
