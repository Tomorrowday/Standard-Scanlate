from __future__ import annotations

import copy
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

from .common import (
    DAY_OPTIONS,
    DEFAULT_HEADERS,
    DAY_SLUGS,
    ProviderError,
    TtlCache,
    clean_title,
    date_part,
    get_text,
    make_item,
    parse_weekday,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://shonenjumpplus.com"
SERIES_URL = f"{SITE_BASE}/series"
ONESHOT_URL = f"{SITE_BASE}/series/oneshot"
FINISHED_URL = f"{SITE_BASE}/series/finished"
HOME_URL = f"{SITE_BASE}/"
VIEWER_API = f"{SITE_BASE}/api/viewer/pagination_readable_products"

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
DAYS = [dict(item) for item in DAY_OPTIONS]
CACHE = TtlCache()
CATALOG_TTL = 900.0

_JST = timezone(timedelta(hours=9))
_EPISODE_ID_RE = re.compile(r"/episode/(\d+)")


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
            return str(value)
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


def _jst_today() -> date:
    return datetime.now(timezone.utc).astimezone(_JST).date()


def _parse_series_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add_card(li: Any, day: str | None) -> None:
        anchor = li.select_one("a[href]")
        href = str(anchor.get("href") or "") if anchor is not None else ""
        if not href:
            return
        url = urljoin(SITE_BASE + "/", href)
        key = _url_key(url)
        if key in seen:
            return
        title_el = li.select_one(".series-list-title") or li.select_one("h2")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            return
        seen.add(key)
        author_el = li.select_one(".series-list-author")
        tagline_el = li.select_one(".series-list-tagline")
        cards.append(
            {
                "id": _episode_id(url) or key,
                "url": url,
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                "description": strip_markup(
                    tagline_el.get_text(" ", strip=True) if tagline_el else None
                ),
                "cover_url": _image_url(li.select_one("img")),
                "day": day,
            }
        )

    for heading in soup.select("h2.series-list-date-week"):
        classes = {str(value).lower() for value in (heading.get("class") or [])}
        day = next((value for value in classes if value in DAY_SLUGS), None) or parse_weekday(
            heading.get_text(" ", strip=True)
        )
        node = heading.find_next_sibling()
        while node is not None:
            node_classes = [str(value) for value in (node.get("class") or [])]
            if node.name == "h2" and "series-list-date-week" in node_classes:
                break
            if node.name == "ul" and "series-list" in node_classes:
                for li in node.select("li.series-list-item"):
                    add_card(li, day)
            node = node.find_next_sibling()

    # На страницах ваншотов и завершённых серий разбивки по дням нет.
    for li in soup.select("li.series-list-item"):
        add_card(li, None)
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


def _episode_dates(episodes: Any) -> tuple[str | None, str | None]:
    if not isinstance(episodes, list):
        return None, None
    today = _jst_today()
    published: list[date] = []
    future: list[date] = []
    for item in episodes:
        if not isinstance(item, dict):
            continue
        date_text = _jst_date(item.get("display_open_at"))
        if not date_text:
            continue
        try:
            parsed = date.fromisoformat(date_text)
        except ValueError:
            continue
        if parsed > today:
            future.append(parsed)
        else:
            published.append(parsed)
    latest = max(published).isoformat() if published else None
    next_date = min(future).isoformat() if future else None
    return latest, next_date


def _fetch_details(urls: list[str]) -> dict[str, dict[str, Any]]:
    if not urls:
        return {}
    results: dict[str, dict[str, Any]] = {}
    with httpx.Client(headers=dict(DEFAULT_HEADERS), timeout=45.0, follow_redirects=True) as client:
        def load(url: str) -> tuple[str, dict[str, Any] | None]:
            try:
                response = client.get(url)
                if response.status_code != 200:
                    return url, None
                detail = _parse_episode_detail(response.text)
                series_id = detail.get("series_id")
                if series_id:
                    try:
                        api_response = client.get(
                            VIEWER_API,
                            params={
                                "type": "episode",
                                "aggregate_id": series_id,
                                "offset": 0,
                                "limit": 50,
                                "sort_order": "desc",
                                "is_guest": "1",
                            },
                            headers={"Accept": "application/json", "Referer": url},
                        )
                        if api_response.status_code == 200:
                            latest, next_date = _episode_dates(api_response.json())
                            if latest:
                                detail["updated_at"] = latest
                            if next_date:
                                detail["next_date"] = next_date
                    except (httpx.HTTPError, ValueError, TypeError):
                        pass
                return url, detail
            except (httpx.HTTPError, ValueError, TypeError, AttributeError):
                return url, None

        with ThreadPoolExecutor(max_workers=min(24, len(urls))) as executor:
            for url, detail in executor.map(load, urls):
                if detail:
                    results[_url_key(url)] = detail
    return results


def _make_ongoing_item(card: dict[str, Any], detail: dict[str, Any]) -> dict[str, Any]:
    next_date = detail.get("next_date")
    schedule = detail.get("schedule")
    next_update = schedule or (f"Следующая глава: {next_date}" if next_date else None)
    return make_item(
        source="jumpplus",
        source_name="Shonen Jump+",
        external_id=str(detail.get("series_id") or card["id"]),
        title=card["title"],
        url=card["url"],
        cover_url=detail.get("cover_url") or card.get("cover_url"),
        description=detail.get("description") or card.get("description"),
        genres=[],
        kind="manga",
        status="ongoing",
        status_name="Выходит",
        aired_on=detail.get("aired_on"),
        updated_at=detail.get("updated_at"),
        publisher="少年ジャンプ＋",
        author=card.get("author"),
        next_update=next_update,
        next_update_date=next_date,
        day=card.get("day"),
    )


def _load_ongoing(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(SERIES_URL, referer=SITE_BASE + "/")
        cards = _parse_series_page(html_text)
        if not cards:
            raise ProviderError("Shonen Jump+: не удалось получить список тайтлов")
        details = _fetch_details([card["url"] for card in cards])
        items: list[dict[str, Any]] = []
        for card in cards:
            detail = details.get(_url_key(card["url"])) or {}
            items.append(_make_ongoing_item(card, detail))
        return items

    return CACHE.get_or_load("jumpplus:ongoing", CATALOG_TTL, refresh, loader)


def _load_card_catalog(
    url: str,
    cache_key: str,
    refresh: bool,
    *,
    kind: str,
    status: str,
    status_name: str,
    error_message: str,
) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(url, referer=SITE_BASE + "/")
        cards = _parse_series_page(html_text)
        if not cards:
            raise ProviderError(error_message)
        return [
            make_item(
                source="jumpplus",
                source_name="Shonen Jump+",
                external_id=card["id"],
                title=card["title"],
                url=card["url"],
                cover_url=card.get("cover_url"),
                description=card.get("description"),
                genres=[],
                kind=kind,
                status=status,
                status_name=status_name,
                publisher="少年ジャンプ＋",
                author=card.get("author"),
            )
            for card in cards
        ]

    return CACHE.get_or_load(cache_key, CATALOG_TTL, refresh, loader)


def _load_oneshots(refresh: bool = False) -> list[dict[str, Any]]:
    return _load_card_catalog(
        ONESHOT_URL,
        "jumpplus:oneshots",
        refresh,
        kind="one_shot",
        status="ongoing",
        status_name="Ваншот",
        error_message="Shonen Jump+: не удалось получить список ваншотов",
    )


def _load_finished(refresh: bool = False) -> list[dict[str, Any]]:
    return _load_card_catalog(
        FINISHED_URL,
        "jumpplus:finished",
        refresh,
        kind="manga",
        status="completed",
        status_name="Завершён",
        error_message="Shonen Jump+: не удалось получить список завершённых серий",
    )


def _parse_ranking_page(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()
    for li in soup.select("li.js-total-ranking-list"):
        anchor = li.select_one("a[href]")
        href = str(anchor.get("href") or "") if anchor is not None else ""
        if not href:
            continue
        url = urljoin(SITE_BASE + "/", href)
        key = _url_key(url)
        if key in seen:
            continue
        title_el = li.select_one(".total-ranking-item-title-pc") or li.select_one("h3")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        seen.add(key)
        author_el = li.select_one(".total-ranking-item-author-pc") or li.select_one("h4")
        entries.append(
            {
                "id": _episode_id(url) or key,
                "url": url,
                "title": title,
                "author": clean_title(author_el.get_text(" ", strip=True)) if author_el else None,
                "cover_url": _image_url(li.select_one("img")),
                "rank": len(entries) + 1,
            }
        )
    return entries


def _load_ranking(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        html_text = get_text(HOME_URL, referer=SITE_BASE + "/")
        entries = _parse_ranking_page(html_text)
        if not entries:
            raise ProviderError("Shonen Jump+: не удалось разобрать рейтинг на главной")
        return entries

    return CACHE.get_or_load("jumpplus:ranking", CATALOG_TTL, refresh, loader)


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    # На Shonen Jump+ жанры в списках и карточках не публикуются.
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
        raise ProviderError(f"Неизвестная лента Shonen Jump+: {feed}")

    if feed == "ranking":
        ranking = _load_ranking(refresh)
        catalog = _load_ongoing(refresh)
        by_url = {_url_key(item["url"]): item for item in catalog}
        by_title = {str(item.get("title") or "").casefold(): item for item in catalog}
        items = []
        for entry in ranking:
            base = by_url.get(_url_key(entry["url"])) or by_title.get(
                str(entry.get("title") or "").casefold()
            )
            if base is not None:
                item = copy.deepcopy(base)
            else:
                item = make_item(
                    source="jumpplus",
                    source_name="Shonen Jump+",
                    external_id=entry["id"],
                    title=entry["title"],
                    url=entry["url"],
                    cover_url=entry.get("cover_url"),
                    genres=[],
                    kind="manga",
                    status="ongoing",
                    status_name="Выходит",
                    publisher="少年ジャンプ＋",
                    author=entry.get("author"),
                )
            item["rank"] = entry["rank"]
            items.append(item)
        default_sort = "ranking"
    elif feed == "one_shot":
        items = copy.deepcopy(_load_oneshots(refresh))
        default_sort = "latest"
    elif feed == "finished":
        items = copy.deepcopy(_load_finished(refresh))
        default_sort = "latest"
    else:
        items = copy.deepcopy(_load_ongoing(refresh))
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
