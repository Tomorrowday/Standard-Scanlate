from __future__ import annotations

from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from .common import (
    ProviderError,
    TtlCache,
    clean_title,
    fetch_parallel,
    get_text,
    make_item,
    parse_month_day,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://kuragebunch.com"
HOME_URL = SITE_BASE + "/"
FEEDS = [{"id": "new", "name": "Новые тайтлы"}]
KINDS: list[dict[str, str]] = []
CACHE = TtlCache()
CATALOG_TTL = 900.0


def _image_url(element: Any) -> str | None:
    if element is None:
        return None
    for key in ("data-src", "data-original", "src"):
        value = element.get(key)
        if value and "spacer" not in str(value):
            return str(value)
    return None


def _parse_new_serials(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.select("a.episode-link"):
        badge = anchor.select_one(".badge-status")
        if badge is None or "新連載" not in badge.get_text(" ", strip=True):
            continue
        href = str(anchor.get("href") or "")
        if not href:
            continue
        url = urljoin(SITE_BASE + "/", href)
        if url in seen:
            continue
        title_el = anchor.select_one(".episode-link-title h4") or anchor.select_one("h4")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        seen.add(url)
        author_el = anchor.select_one(".episode-link-title h5") or anchor.select_one("h5")
        image_el = anchor.select_one(".episode-link-thumb img")
        future_el = anchor.select_one(".future-episode")
        free_el = anchor.select_one(".free-episode-status")
        cards.append(
            {
                "url": url,
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                "cover_url": _image_url(image_el),
                "next_update": clean_title(future_el.get_text(" ", strip=True)) if future_el else None,
                "free_text": clean_title(free_el.get_text(" ", strip=True)) if free_el else None,
            }
        )
    return cards


def _parse_detail(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
    cover = soup.select_one('meta[property="og:image"]')
    return {
        "description": strip_markup(desc.get("content") if desc else None),
        "cover_url": str(cover.get("content")) if cover and cover.get("content") else None,
    }


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(HOME_URL, referer=SITE_BASE + "/")
        cards = _parse_new_serials(html_text)
        if not cards:
            raise ProviderError("Kurage Bunch: на главной странице не найдено новых тайтлов")
        pages = fetch_parallel([card["url"] for card in cards], referer=SITE_BASE + "/", workers=6)
        items: list[dict[str, Any]] = []
        for card, page_html in zip(cards, pages):
            detail = _parse_detail(page_html) if page_html else {}
            external_id = card["url"].rstrip("/").rsplit("/", 1)[-1]
            next_text = card.get("next_update")
            items.append(
                make_item(
                    source="kuragebunch",
                    source_name="Kurage Bunch",
                    external_id=external_id,
                    title=card["title"],
                    url=card["url"],
                    cover_url=card.get("cover_url") or detail.get("cover_url"),
                    description=detail.get("description"),
                    genres=[],
                    publisher="くらげバンチ",
                    author=card.get("author"),
                    next_update=next_text,
                    next_update_date=parse_month_day(next_text),
                )
            )
        return items

    return CACHE.get_or_load("kuragebunch:catalog", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    _load_catalog(refresh)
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
    if feed != "new":
        raise ProviderError(f"Неизвестная лента Kurage Bunch: {feed}")
    catalog = _load_catalog(refresh)
    needle = query.casefold().strip()
    filtered: list[dict[str, Any]] = []
    for item in catalog:
        if day and item.get("day") != day:
            continue
        if needle:
            haystack = " ".join(
                filter(None, [item.get("title"), item.get("author"), item.get("description")])
            ).casefold()
            if needle not in haystack:
                continue
        filtered.append(item)
    sort_feed_items(filtered, sort, "latest")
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
