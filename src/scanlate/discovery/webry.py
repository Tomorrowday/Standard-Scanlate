from __future__ import annotations

import copy
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .common import (
    DAY_OPTIONS,
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    fetch_parallel,
    get_text,
    make_item,
    parse_weekday,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://www.sunday-webry.com"
SERIES_URL = f"{SITE_BASE}/series"
HOME_URL = f"{SITE_BASE}/"

FEEDS = [
    {"id": "new", "name": "Новые тайтлы"},
    {"id": "ranking", "name": "Рейтинг"},
    {"id": "all", "name": "Все тайтлы"},
]
KINDS: list[dict[str, str]] = []
DAYS = [dict(item) for item in DAY_OPTIONS]
CACHE = TtlCache()
CATALOG_TTL = 900.0

_JST = timezone(timedelta(hours=9))
_THUMBNAIL_ID_RE = re.compile(
    r"/(?:series-thumbnail|series-sub-thumbnail[^/]*|episode-thumbnail)/(\d+)-"
)


def _url_key(url: str) -> str:
    return urlsplit(url).path.rstrip("/")


def _image_url(element: Any) -> str | None:
    if element is None:
        return None
    for key in ("data-src", "data-original", "src"):
        value = element.get(key)
        if value and "spacer" not in str(value):
            return str(value)
    return None


def _series_id_from_thumbnail(url: str | None) -> str | None:
    if not url:
        return None
    match = _THUMBNAIL_ID_RE.search(unquote(str(url)))
    return match.group(1) if match else None


def _episode_id_from_url(url: str) -> str | None:
    path = urlsplit(url).path.rstrip("/")
    if "/episode/" not in path:
        return None
    value = path.rsplit("/", 1)[-1]
    return value if value.isdigit() else None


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


def _parse_series_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()

    for section in soup.select(".series-section"):
        heading_el = section.select_one(".series-section-title")
        heading = clean_title(heading_el.get_text(" ", strip=True)) if heading_el else ""
        day = parse_weekday(heading)
        is_completed = "連載終了" in heading
        for li in section.select("li.webry-series-item"):
            link_el = li.select_one("a.webry-series-item-link") or li.select_one(
                "a.episode-link.first"
            )
            href = str(link_el.get("href") or "") if link_el is not None else ""
            if not href:
                continue
            url = urljoin(SITE_BASE + "/", href)
            key = _url_key(url)
            if key in seen:
                continue
            title_el = li.select_one(".series-title") or li.select_one("h4")
            title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
            if not title:
                continue
            seen.add(key)

            image_el = li.select_one("img")
            cover_url = _image_url(image_el)
            if not cover_url:
                source_el = li.select_one(".thumb-wrapper source[srcset]")
                if source_el is not None:
                    srcset = str(source_el.get("srcset") or "").split(",")[0].strip()
                    cover_url = srcset.split()[0] if srcset else None
            series_id = _series_id_from_thumbnail(cover_url) or _episode_id_from_url(url) or key

            author_el = li.select_one(".author")
            desc_el = li.select_one(".series-short-description")
            label_el = li.select_one(".label")
            badge_el = li.select_one(".series-badge")
            updated_at = _jst_date(badge_el.get("data-datetime")) if badge_el is not None else None

            latest_el = li.select_one("a.test-series-read-latest") or li.select_one(
                "a.episode-link:not(.first)"
            )
            latest_url = str(latest_el.get("href") or "") if latest_el is not None else None

            cards.append(
                {
                    "id": series_id,
                    "url": url,
                    "latest_url": urljoin(SITE_BASE + "/", latest_url) if latest_url else None,
                    "title": title,
                    "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                    "description": strip_markup(desc_el.get_text(" ", strip=True) if desc_el else None),
                    "cover_url": cover_url,
                    "publisher": clean_title(label_el.get_text(" ", strip=True)) if label_el else None,
                    "day": day,
                    "status": "completed" if is_completed else "ongoing",
                    "status_name": "Завершён" if is_completed else "Выходит",
                    "updated_at": updated_at,
                }
            )
    return cards


def _parse_ranking_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for li in soup.select(".top-ranking .ranking-wrapper li"):
        anchor = li.select_one("a[href]")
        href = str(anchor.get("href") or "") if anchor is not None else ""
        if not href:
            continue
        url = urljoin(SITE_BASE + "/", href)
        key = _url_key(url)
        if key in seen:
            continue
        title_el = li.select_one("h4")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        seen.add(key)
        image_el = li.select_one("img")
        cover_url = _image_url(image_el)
        author_el = li.select_one(".author")
        entries.append(
            {
                "id": _series_id_from_thumbnail(cover_url)
                or _episode_id_from_url(url)
                or key,
                "url": url,
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True))
                if author_el
                else None,
                "cover_url": cover_url,
                "rank": len(entries) + 1,
            }
        )
    return entries


def _parse_detail_page(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    result: dict[str, Any] = {"aired_on": None, "description": None}
    script = soup.find("script", id="episode-json")
    if script is not None:
        raw = script.get("data-value") or script.string or ""
        try:
            payload = json.loads(raw) if isinstance(raw, str) else {}
        except ValueError:
            payload = {}
        readable = payload.get("readableProduct") if isinstance(payload, dict) else None
        if isinstance(readable, dict):
            result["aired_on"] = _jst_date(readable.get("publishedAt"))
            series = readable.get("series") if isinstance(readable.get("series"), dict) else {}
            if series.get("title"):
                result["series_title"] = clean_title(series.get("title"))
    desc_meta = soup.select_one('meta[property="og:description"]') or soup.select_one(
        'meta[name="description"]'
    )
    if desc_meta is not None:
        result["description"] = strip_markup(desc_meta.get("content"))
    return result


def _load_home(refresh: bool = False) -> dict[str, Any]:
    def loader() -> dict[str, Any]:
        html_text = get_text(HOME_URL, referer=SITE_BASE + "/")
        return {"ranking": _parse_ranking_page(html_text)}

    return CACHE.get_or_load("webry:home", CATALOG_TTL, refresh, loader)


def _load_details(urls: list[str], refresh: bool = False) -> dict[str, dict[str, Any]]:
    details_by_key: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    missing_keys: list[str] = []
    for url in urls:
        key = _url_key(url)
        if key in details_by_key or key in missing_keys:
            continue
        if not refresh:
            cached = CACHE.get(f"webry:detail:{key}")
            if cached is not None:
                details_by_key[key] = cached
                continue
        missing.append(url)
        missing_keys.append(key)
    if missing:
        pages = fetch_parallel(missing, referer=SITE_BASE + "/", workers=24)
        for key, page_html in zip(missing_keys, pages):
            detail = _parse_detail_page(page_html) if page_html else {}
            CACHE.set(f"webry:detail:{key}", detail, CATALOG_TTL)
            details_by_key[key] = detail
    return details_by_key


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(SERIES_URL, referer=SITE_BASE + "/")
        cards = _parse_series_page(html_text)
        if not cards:
            raise ProviderError("Sunday Webry: не удалось получить список тайтлов")

        # Полные описания и даты старта нужны прежде всего для текущих сериалов;
        # для завершённых достаточно данных карточки, чтобы не обходить сотни страниц.
        detail_cards = [card for card in cards if card.get("status") != "completed"]
        details = _load_details([card["url"] for card in detail_cards], refresh=refresh)
        try:
            home = _load_home(refresh)
        except ProviderError:
            home = {}
        ranks = {
            str(entry.get("id")): entry.get("rank")
            for entry in home.get("ranking") or []
            if entry.get("id") and entry.get("rank")
        }

        items: list[dict[str, Any]] = []
        for card in cards:
            detail = details.get(_url_key(card["url"])) or {}
            items.append(
                make_item(
                    source="webry",
                    source_name="Sunday Webry",
                    external_id=str(card["id"]),
                    title=str(card["title"]),
                    url=str(card["url"]),
                    cover_url=card.get("cover_url"),
                    description=detail.get("description") or card.get("description"),
                    genres=[],
                    kind="manga",
                    status=card.get("status") or "ongoing",
                    status_name=card.get("status_name") or "Выходит",
                    aired_on=detail.get("aired_on"),
                    updated_at=card.get("updated_at"),
                    publisher=card.get("publisher") or "サンデーうぇぶり",
                    author=card.get("author"),
                    rank=ranks.get(str(card["id"])),
                    day=card.get("day"),
                )
            )
        return items

    return CACHE.get_or_load("webry:catalog", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    # На Sunday Webry жанры в карточках и на странице серий не публикуются.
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
        raise ProviderError(f"Неизвестная лента Sunday Webry: {feed}")

    if feed == "ranking":
        home = _load_home(refresh)
        entries = home.get("ranking") or []
        if not entries:
            raise ProviderError("Sunday Webry: на главной странице не найден рейтинг")
        catalog = _load_catalog(refresh)
        by_id = {str(item.get("external_id")): item for item in catalog}
        items: list[dict[str, Any]] = []
        for entry in entries:
            external_id = str(entry.get("id") or "")
            base = by_id.get(external_id)
            if base is not None:
                item = copy.deepcopy(base)
            else:
                item = make_item(
                    source="webry",
                    source_name="Sunday Webry",
                    external_id=external_id or _url_key(str(entry.get("url") or "")),
                    title=str(entry.get("title") or ""),
                    url=str(entry.get("url") or ""),
                    cover_url=entry.get("cover_url"),
                    author=entry.get("author"),
                    publisher="サンデーうぇぶり",
                )
            item["rank"] = entry.get("rank")
            items.append(item)
        default_sort = "ranking"
    else:
        items = copy.deepcopy(_load_catalog(refresh))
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
