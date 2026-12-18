from __future__ import annotations

import copy
import re
from typing import Any
from urllib.parse import unquote, urljoin, urlsplit

from bs4 import BeautifulSoup

from .common import (
    DAY_OPTIONS,
    ProviderError,
    TtlCache,
    clean_title,
    fetch_parallel,
    get_text,
    make_item,
    parse_int,
    parse_month_day,
    parse_slash_date,
    parse_weekday,
    strip_markup,
)

SITE_BASE = "https://yanmaga.jp"
COMICS_URL = f"{SITE_BASE}/comics"
LIST_URL = f"{SITE_BASE}/comics/series"
NEWER_URL = f"{SITE_BASE}/comics/series/newer"
RANKING_URL = f"{SITE_BASE}/ranking?ranking-index=0"
TAGS_URL = f"{SITE_BASE}/tags?kind=comics"

# Порядок дней недели совпадает с порядком секций на странице /comics.
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

RANKING_FEEDS = [
    ("ranking", "総合", "Рейтинг · 総合"),
    ("ranking-original", "オリジナル", "Рейтинг · オリジナル"),
    ("ranking-sexy", "セクシー", "Рейтинг · セクシー"),
    ("ranking-isekai", "異世界", "Рейтинг · 異世界"),
    ("ranking-suspense", "サスペンス", "Рейтинг · サスペンス"),
    ("ranking-outlaw", "アウトロー", "Рейтинг · アウトロー"),
    ("ranking-drama", "ドラマ", "Рейтинг · ドラマ"),
    ("ranking-oneshot", "読み切り", "Рейтинг · 読み切り"),
    ("ranking-action", "アクション", "Рейтинг · アクション"),
    ("ranking-horror", "ホラー", "Рейтинг · ホラー"),
    ("ranking-gag", "ギャグ", "Рейтинг · ギャグ"),
    ("ranking-sports", "スポーツ", "Рейтинг · スポーツ"),
    ("ranking-sf", "SF・ファンタジー", "Рейтинг · SF・ファンタジー"),
    ("ranking-media", "メディア化", "Рейтинг · メディア化"),
]
RANKING_LABELS = {feed_id: label for feed_id, label, _ in RANKING_FEEDS}

FEEDS = [{"id": feed_id, "name": name} for feed_id, _, name in RANKING_FEEDS] + [
    {"id": "new", "name": "Новые тайтлы"},
    {"id": "all", "name": "Все тайтлы"},
]
_KIND_OPTIONS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
KINDS = _KIND_OPTIONS
DAYS = [dict(item) for item in DAY_OPTIONS]
CACHE = TtlCache()
CATALOG_TTL = 900.0


def _url_key(url: str) -> str:
    return unquote(urlsplit(url).path).rstrip("/")


def _cover_from_bg(element: Any) -> str | None:
    if element is None:
        return None
    cover = element.get("data-bg") or element.get("style")
    if cover and "url(" in str(cover):
        match = re.search(r"url\(['\"]?([^'\")]+)", str(cover))
        cover = match.group(1) if match else None
    return str(cover) if cover else None


def _parse_cards(html_text: str) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()
    for anchor in soup.select('a.banner-link[href^="/comics/"]'):
        href = str(anchor.get("href") or "")
        if not href or href.startswith("/comics/series") or href.startswith("/comics/authors"):
            continue
        if href in seen:
            continue
        if anchor.select_one(".title-card-wrapper") is None and anchor.find_parent(id="comic-episodes-newer") is None:
            continue
        seen.add(href)
        title_el = anchor.select_one("h2")
        title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
        if not title:
            continue
        author_el = anchor.select_one(".text-wrapper .date")
        author = clean_title(author_el.get_text(" ", strip=True)) if author_el else None
        image_el = anchor.select_one(".img-bg-wrapper")
        cards.append(
            {
                "url": urljoin(SITE_BASE, href),
                "title": title,
                "author": author,
                "cover_url": _cover_from_bg(image_el),
            }
        )
    return cards


def _parse_comics_page(html_text: str) -> list[dict[str, Any]]:
    """Разбирает /comics: вкладки 連載 / その他 / 読み切り и дни недели."""
    soup = BeautifulSoup(html_text, "html.parser")
    cards: list[dict[str, Any]] = []
    seen: set[str] = set()

    def collect(container: Any, *, kind: str, day: str | None = None, day_indexed: bool = False) -> None:
        if container is None:
            return
        day_sections = container.select(".mod-book-series-contents-item")
        if day_indexed and day_sections:
            for index, day_section in enumerate(day_sections):
                current_day = WEEKDAYS[index] if index < len(WEEKDAYS) else None
                collect_cards(day_section, kind=kind, day=current_day)
        else:
            collect_cards(container, kind=kind, day=day)

    def collect_cards(container: Any, *, kind: str, day: str | None) -> None:
        for anchor in container.select('a.mod-book-link[href^="/comics/"]'):
            href = str(anchor.get("href") or "")
            if not href or href.startswith("/comics/series") or href.startswith("/comics/authors"):
                continue
            key = _url_key(urljoin(SITE_BASE, href))
            if key in seen:
                continue
            title_el = anchor.select_one(".mod-book-title") or anchor.select_one("h2")
            title = clean_title(title_el.get_text(" ", strip=True)) if title_el else None
            if not title:
                continue
            seen.add(key)
            desc_el = anchor.select_one(".mod-book-description")
            image_el = anchor.select_one("img")
            cover = None
            if image_el is not None:
                cover = image_el.get("data-src") or image_el.get("src")
                if cover and "spacer" in str(cover):
                    cover = None
            cards.append(
                {
                    "url": urljoin(SITE_BASE, href),
                    "title": title,
                    "description": strip_markup(desc_el.get_text(" ", strip=True) if desc_el else None),
                    "cover_url": str(cover) if cover else None,
                    "kind": kind,
                    "day": day,
                }
            )

    collect(soup.select_one("#comic-series"), kind="manga", day_indexed=True)
    other = soup.select_one("#comic-other")
    collect(other, kind="manga", day=None)
    one_shot = soup.select_one("#comic-one_shot")
    collect(one_shot, kind="one_shot", day=None)
    return cards


def _parse_detail(html_text: str) -> dict[str, Any]:
    soup = BeautifulSoup(html_text, "html.parser")
    genres: list[str] = []
    for anchor in soup.select(".detailv2-tag a.ga-tag, .tag-button a.ga-tag"):
        text = clean_title(anchor.get_text(" ", strip=True))
        if not text:
            continue
        name = text.lstrip("#＃").strip()
        if name and name not in genres:
            genres.append(name)
    if not genres:
        tag_el = soup.select_one(".detailv2-tag")
        if tag_el is not None:
            for piece in re.split(r"[#＃]", tag_el.get_text(" ", strip=True)):
                name = clean_title(piece)
                if name and name not in genres:
                    genres.append(name)

    desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
    description = strip_markup(desc.get("content") if desc else None)
    cover = soup.select_one('meta[property="og:image"]')
    cover_url = str(cover.get("content")) if cover and cover.get("content") else None

    next_text = None
    next_el = soup.select_one(".detailv2-link-note-next")
    if next_el is not None:
        next_text = clean_title(next_el.get_text(" ", strip=True))
    if not next_text:
        weekly_el = soup.select_one(".detailv2-link-note-weekly")
        if weekly_el is not None:
            next_text = clean_title(weekly_el.get_text(" ", strip=True))
    next_date = parse_slash_date(next_text) or parse_month_day(next_text)

    weekly_el = soup.select_one(".detailv2-link-note-weekly")
    weekly_text = clean_title(weekly_el.get_text(" ", strip=True)) if weekly_el is not None else None

    episode_items = soup.select("li.mod-episode-item")
    count_el = soup.select_one(".mod-episode [data-count]") or soup.select_one(".mod-episode[data-count]")
    episodes_count = None
    if count_el is not None:
        episodes_count = parse_int(count_el.get("data-count"))
    if episodes_count is None and episode_items:
        episodes_count = len(episode_items)

    dates: list[str] = []
    for li in soup.select("li.mod-episode-item"):
        # Будущие (ещё не опубликованные) главы помечены отдельным классом.
        if li.select_one(".mod-episode-nopublic, .mod-episode-date-before-publication"):
            continue
        time_el = li.select_one("time")
        if time_el is None:
            continue
        parsed = parse_slash_date(time_el.get_text(" ", strip=True))
        if parsed:
            dates.append(parsed)
    aired_on = min(dates) if dates else None
    last_chapter_at = max(dates) if dates else None

    return {
        "description": description,
        "cover_url": cover_url,
        "genres": genres,
        "next_update": next_text,
        "next_update_date": next_date,
        "chapters": episodes_count,
        "aired_on": aired_on,
        "updated_at": last_chapter_at,
        "day": parse_weekday(weekly_text),
    }


def _parse_ranking(html_text: str) -> dict[str, list[dict[str, Any]]]:
    soup = BeautifulSoup(html_text, "html.parser")
    labels: dict[str, str] = {}
    for button in soup.select("a.mod-ranking-v2-selector-button[aria-controls]"):
        label = clean_title(button.get_text(" ", strip=True))
        panel_id = button.get("aria-controls")
        if label and panel_id:
            labels[str(panel_id)] = label
    panels: dict[str, list[dict[str, Any]]] = {}
    for panel_id, label in labels.items():
        panel = soup.find(id=panel_id)
        if panel is None:
            continue
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for anchor in panel.select("a.ga-top-ranking-item"):
            href = str(anchor.get("href") or "")
            if not href.startswith("/comics/"):
                continue
            url = urljoin(SITE_BASE, href)
            key = _url_key(url)
            if key in seen:
                continue
            seen.add(key)
            title_el = anchor.select_one(".mod-ranking-v2-title")
            title = clean_title(anchor.get("data-name") or (title_el.get_text(" ", strip=True) if title_el else None))
            if not title:
                continue
            rank = parse_int(anchor.get("data-rank")) or len(entries) + 1
            desc_el = anchor.select_one(".mod-ranking-v2-description")
            image_el = anchor.select_one("img")
            cover = None
            if image_el is not None:
                cover = image_el.get("data-src") or image_el.get("src")
                if cover and "spacer" in str(cover):
                    cover = None
            entries.append(
                {
                    "url": url,
                    "title": title,
                    "rank": rank,
                    "description": strip_markup(desc_el.get_text(" ", strip=True) if desc_el else None),
                    "cover_url": str(cover) if cover else None,
                }
            )
        panels[label] = entries
    return panels


def _load_rankings(refresh: bool = False) -> dict[str, list[dict[str, Any]]]:
    def loader() -> dict[str, list[dict[str, Any]]]:
        html_text = get_text(RANKING_URL, referer=SITE_BASE + "/")
        panels = _parse_ranking(html_text)
        if not panels:
            raise ProviderError("YanMaga: на странице рейтинга не найдено вкладок")
        return panels

    return CACHE.get_or_load("yanmaga:rankings", CATALOG_TTL, refresh, loader)


def _load_base(refresh: bool = False) -> dict[str, Any]:
    """Быстрый список карточек без обхода страниц тайтлов."""

    def loader() -> dict[str, Any]:
        series_html = get_text(LIST_URL, referer=SITE_BASE + "/")
        cards_by_key: dict[str, dict[str, Any]] = {}

        for card in _parse_cards(series_html):
            key = _url_key(card["url"])
            cards_by_key[key] = dict(card)

        try:
            comics_html = get_text(COMICS_URL, referer=SITE_BASE + "/")
            for card in _parse_comics_page(comics_html):
                key = _url_key(card["url"])
                target = cards_by_key.setdefault(key, dict(card))
                for field in ("description", "cover_url", "kind", "day", "author"):
                    if card.get(field) and not target.get(field):
                        target[field] = card[field]
                target.setdefault("kind", card.get("kind") or "manga")
        except ProviderError:
            pass

        try:
            rankings = _load_rankings(refresh)
        except ProviderError:
            rankings = {}

        overall_ranks: dict[str, int] = {}
        for entry in rankings.get("総合", []):
            overall_ranks[_url_key(entry["url"])] = entry["rank"]

        for label in RANKING_LABELS.values():
            for entry in rankings.get(label, []):
                key = _url_key(entry["url"])
                if key not in cards_by_key:
                    cards_by_key[key] = {
                        "url": entry["url"],
                        "title": entry["title"],
                        "author": None,
                        "cover_url": entry.get("cover_url"),
                        "description": entry.get("description"),
                        "kind": "one_shot" if label == "読み切り" else "manga",
                        "day": None,
                    }

        cards = list(cards_by_key.values())
        if not cards:
            raise ProviderError("YanMaga: не найдено карточек тайтлов")
        return {"cards": cards, "overall_ranks": overall_ranks}

    return CACHE.get_or_load("yanmaga:base", CATALOG_TTL, refresh, loader)


def _load_details(urls: list[str], refresh: bool = False) -> dict[str, dict[str, Any]]:
    details_by_key: dict[str, dict[str, Any]] = {}
    missing: list[str] = []
    missing_keys: list[str] = []
    for url in urls:
        key = _url_key(url)
        if key in details_by_key or key in missing_keys:
            continue
        if not refresh:
            cached = CACHE.get(f"yanmaga:detail:{key}")
            if cached is not None:
                details_by_key[key] = cached
                continue
        missing.append(url)
        missing_keys.append(key)
    if missing:
        pages = fetch_parallel(missing, referer=SITE_BASE + "/", workers=24)
        for key, page_html in zip(missing_keys, pages):
            detail = _parse_detail(page_html) if page_html else {}
            CACHE.set(f"yanmaga:detail:{key}", detail, CATALOG_TTL)
            details_by_key[key] = detail
    return details_by_key


def _build_items(
    cards: list[dict[str, Any]],
    details_by_key: dict[str, dict[str, Any]],
    overall_ranks: dict[str, int],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for card in cards:
        url = card["url"]
        on_key = _url_key(url)
        details = details_by_key.get(on_key) or {}
        external_id = url.rstrip("/").rsplit("/", 1)[-1]
        kind = card.get("kind") or "manga"
        is_one_shot = kind == "one_shot"
        items.append(
            make_item(
                source="yanmaga",
                source_name="YanMaga",
                external_id=external_id,
                title=card["title"],
                url=url,
                cover_url=details.get("cover_url") or card.get("cover_url"),
                description=details.get("description") or card.get("description"),
                genres=details.get("genres") or [],
                kind=kind,
                status="ongoing",
                status_name="Ваншот" if is_one_shot else "Выходит",
                aired_on=details.get("aired_on"),
                updated_at=details.get("updated_at"),
                chapters=details.get("chapters"),
                author=card.get("author"),
                publisher="ヤンマガWeb",
                next_update=details.get("next_update"),
                next_update_date=details.get("next_update_date"),
                rank=overall_ranks.get(on_key),
                day=card.get("day") or details.get("day"),
            )
        )
    return items


def _load_catalog(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        base = _load_base(refresh)
        cards = base["cards"]
        details = _load_details([card["url"] for card in cards], refresh=refresh)
        return _build_items(cards, details, base["overall_ranks"])

    return CACHE.get_or_load("yanmaga:catalog", CATALOG_TTL, refresh, loader)


def _parse_tags(html_text: str) -> list[str]:
    soup = BeautifulSoup(html_text, "html.parser")
    names: list[str] = []
    for anchor in soup.select('a.ga-tag[href*="kind=tags"], a[href*="/search?kind=tags"]'):
        text = anchor.get_text(" ", strip=True)
        for piece in re.split(r"[#＃]", text):
            name = clean_title(piece)
            if name and name not in names:
                names.append(name)
    return names


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    def loader() -> list[dict[str, Any]]:
        try:
            names = _parse_tags(get_text(TAGS_URL, referer=SITE_BASE + "/"))
        except ProviderError:
            names = []
        if not names:
            catalog = _load_catalog(refresh)
            for item in catalog:
                for name in item.get("genres") or []:
                    if name not in names:
                        names.append(name)
        return [{"id": name, "name": name} for name in sorted(names)]

    return CACHE.get_or_load("yanmaga:genres", 24 * 60 * 60.0, refresh, loader)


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
        raise ProviderError(f"Неизвестная лента YanMaga: {feed}")

    ranking_label = RANKING_LABELS.get(feed)
    if ranking_label is not None:
        rankings = _load_rankings(refresh)
        entries = rankings.get(ranking_label)
        if not entries:
            raise ProviderError(f"YanMaga: не найдена вкладка рейтинга {ranking_label}")
        base = _load_base(refresh)
        by_key = {_url_key(card["url"]): card for card in base["cards"]}
        entry_cards: list[dict[str, Any]] = []
        entry_ranks: dict[str, int] = {}
        for index, entry in enumerate(entries, start=1):
            key = _url_key(entry["url"])
            card = by_key.get(key)
            if card is None:
                continue
            entry_cards.append(card)
            entry_ranks[key] = entry.get("rank") or index
        details = _load_details([card["url"] for card in entry_cards], refresh=refresh)
        items = _build_items(entry_cards, details, base["overall_ranks"])
        for item in items:
            item["rank"] = entry_ranks.get(_url_key(item["url"]), item.get("rank"))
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
