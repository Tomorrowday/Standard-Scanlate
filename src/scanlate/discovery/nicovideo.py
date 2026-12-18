from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from .common import (
    ProviderError,
    clean_title,
    get_text,
    make_item,
    parse_int,
    parse_slash_date,
    sort_feed_items,
    strip_markup,
)

SITE_BASE = "https://manga.nicovideo.jp"
SP_BASE = "https://sp.manga.nicovideo.jp"
LIST_URL = f"{SITE_BASE}/manga/list"
FEEDS = [{"id": "new", "name": "Новые тайтлы"}]
KINDS = [
    {"value": "manga", "label": "Манга"},
    {"value": "one_shot", "label": "Ваншот"},
]
GENRES = [
    {"id": "shonen", "name": "少年マンガ"},
    {"id": "seinen", "name": "青年マンガ"},
    {"id": "shojo", "name": "少女マンガ"},
    {"id": "josei", "name": "女性マンガ"},
    {"id": "yonkoma", "name": "4コママンガ"},
    {"id": "other", "name": "その他マンガ"},
    {"id": "fan", "name": "ファンコミック"},
]
CATEGORY_TO_ID = {
    "少年マンガ": "shonen",
    "青年マンガ": "seinen",
    "少女マンガ": "shojo",
    "女性マンガ": "josei",
    "4コママンガ": "yonkoma",
    "その他マンガ": "other",
    "ファンコミック": "fan",
}


def fetch_genres(refresh: bool = False) -> list[dict[str, Any]]:
    return [dict(item) for item in GENRES]


def _parse_items(html_text: str) -> tuple[list[dict[str, Any]], int | None]:
    soup = BeautifulSoup(html_text, "html.parser")
    root = soup.select_one("#mg_main_column")
    total = parse_int(root.get("data-count")) if root is not None else None
    items: list[dict[str, Any]] = []
    for card in soup.select("#comic_list li.mg_item"):
        title_link = card.select_one(".mg_body .title a") or card.select_one(".mg_title a")
        if title_link is None:
            continue
        href = str(title_link.get("href") or "")
        match = re.search(r"/comic/(\d+)", href)
        if not match:
            continue
        comic_id = match.group(1)
        title = clean_title(title_link.get_text(" ", strip=True))
        if not title:
            continue
        desc_el = card.select_one(".mg_body .description")
        image_el = card.select_one(".mg_thumb_img img")
        cover = None
        if image_el is not None:
            cover = image_el.get("src") or image_el.get("data-original") or image_el.get("data-src")
        author_el = card.select_one(".mg_author")
        author = clean_title(author_el.get_text(" ", strip=True)) if author_el else None
        if author:
            author = re.sub(r"^作者[:：]\s*", "", author).strip() or None
        category_el = card.select_one(".mg_description_header .category") or card.select_one(".mg_icon .category")
        category = None
        if category_el is not None:
            category = clean_title(category_el.get_text(" ", strip=True))
            if category:
                category = category.strip("[]［］")
        created_el = card.select_one(".mg_date .date.created")
        aired_on = parse_slash_date(created_el.get_text(" ", strip=True)) if created_el else None
        updated_el = card.select_one(".mg_date .date.updated")
        updated_at = parse_slash_date(updated_el.get_text(" ", strip=True)) if updated_el else None
        status_el = card.select_one(".mg_status__inner")
        status_text = clean_title(status_el.get_text(" ", strip=True)) if status_el else None
        chapters = None
        if status_text:
            episode_match = re.match(r"(\d+)", status_text)
            if episode_match:
                chapters = int(episode_match.group(1))
        is_one_shot = "読切" in title or "読切り" in title
        genres = [category] if category else []
        items.append(
            make_item(
                source="nicovideo",
                source_name="NicoNico Manga",
                external_id=comic_id,
                title=title,
                url=f"{SP_BASE}/comic/{comic_id}",
                cover_url=str(cover) if cover else None,
                description=strip_markup(desc_el.get_text(" ", strip=True) if desc_el else None),
                genres=genres,
                kind="one_shot" if is_one_shot else "manga",
                status="ongoing",
                status_name="Ваншот" if is_one_shot else "Выходит",
                aired_on=aired_on,
                updated_at=updated_at,
                chapters=chapters,
                publisher="ニコニコ漫画",
                author=author,
            )
        )
    return items, total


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
        raise ProviderError(f"Неизвестная лента NicoNico Manga: {feed}")
    params: dict[str, Any] = {"sort": "manga_created", "page": page}
    if genre:
        slug = genre if genre in {item["id"] for item in GENRES} else CATEGORY_TO_ID.get(genre)
        if slug:
            params["category"] = slug
    if query.strip():
        params["q"] = query.strip()
    url = f"{LIST_URL}?{urlencode(params)}"
    html_text = get_text(url, referer=SITE_BASE + "/")
    raw_items, raw_total = _parse_items(html_text)
    raw_count = len(raw_items)
    items = raw_items
    if kind:
        items = [item for item in raw_items if item.get("kind") == kind]
    if day:
        items = [item for item in items if item.get("day") == day]
    sort_feed_items(items, sort, "")
    # Пагинация считается по исходной выдаче сайта, а не по отфильтрованной
    # локально странице, иначе после фильтра по типу пропадает кнопка «Далее».
    has_more = page * 20 < raw_total if raw_total is not None else raw_count >= 20
    return {
        "items": items,
        "page": page,
        "limit": raw_count or 20,
        "total": None if kind else raw_total,
        "has_more": has_more,
    }
