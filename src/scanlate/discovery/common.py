from __future__ import annotations

import copy
import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from typing import Any, Callable

import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept-Language": "ja,en;q=0.8",
}


class ProviderError(Exception):
    """Внешний каталог недоступен или вернул неожиданный ответ."""


_BBCODE_RE = re.compile(r"\[/?(?:url|img|quote|b|i|u|spoiler|code)(?:=[^\]]*)?\]", re.I)


def strip_markup(value: Any) -> str | None:
    """Убирает HTML/BBCode из описания и нормализует пробелы."""
    if value is None:
        return None
    text = str(value)
    if not text.strip():
        return None
    if "<" in text and ">" in text:
        text = BeautifulSoup(text, "html.parser").get_text(" ")
    text = _BBCODE_RE.sub(" ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if not text or text.lower() in {"нет описания", "описание отсутствует"}:
        return None
    return text


def clean_title(value: Any) -> str | None:
    if value is None:
        return None
    text = re.sub(r"\s+", " ", str(value)).strip()
    return text or None


def date_part(value: Any) -> str | None:
    text = str(value or "").strip()
    if len(text) >= 10 and re.fullmatch(r"\d{4}-\d{2}-\d{2}", text[:10]):
        return text[:10]
    return None


def parse_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        number = float(str(value).replace(",", "."))
    except ValueError:
        return None
    return number if number > 0 else None


def parse_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(float(str(value)))
    except ValueError:
        return None


def parse_slash_date(value: Any) -> str | None:
    """Извлекает дату из '2026/12/17', '2026-12-17', '12/17' и т.п."""
    if not value:
        return None
    text = str(value)
    match = re.search(r"(\d{4})[/.\-年](\d{1,2})[/.\-月](\d{1,2})", text)
    if match:
        return f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
    return None


def parse_month_day(value: Any) -> str | None:
    """Для анонсов вида '12月25日' или '01/19' подбирает ближайшую будущую дату."""
    if not value:
        return None
    match = re.search(r"(\d{1,2})\s*(?:月|/)\s*(\d{1,2})", str(value))
    if not match:
        return None
    month, day = int(match.group(1)), int(match.group(2))
    if not (1 <= month <= 12 and 1 <= day <= 31):
        return None
    from datetime import date, datetime, timedelta, timezone

    today = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=9))).date()
    for year in (today.year, today.year + 1):
        try:
            candidate = date(year, month, day)
        except ValueError:
            return None
        if candidate >= today:
            return candidate.isoformat()
    return None


def make_client(*, referer: str | None = None, timeout: float = 30.0) -> httpx.Client:
    headers = dict(DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    return httpx.Client(headers=headers, timeout=timeout, follow_redirects=True)


def get_text(url: str, *, referer: str | None = None, timeout: float = 30.0) -> str:
    try:
        with make_client(referer=referer, timeout=timeout) as client:
            response = client.get(url)
    except httpx.HTTPError as exc:
        raise ProviderError(f"Сайт недоступен: {exc}") from exc
    if response.status_code == 403:
        raise ProviderError("Сайт вернул HTTP 403 (возможно, доступ ограничен по IP)")
    if response.status_code != 200:
        raise ProviderError(f"Сайт вернул HTTP {response.status_code}")
    return response.text


def get_json(url: str, *, params: Any = None, referer: str | None = None, timeout: float = 30.0) -> Any:
    try:
        with make_client(referer=referer, timeout=timeout) as client:
            response = client.get(url, params=params)
    except httpx.HTTPError as exc:
        raise ProviderError(f"API недоступен: {exc}") from exc
    if response.status_code == 403:
        raise ProviderError("API вернул HTTP 403 (возможно, доступ ограничен по IP)")
    if response.status_code != 200:
        raise ProviderError(f"API вернул HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError as exc:
        raise ProviderError("API вернул не JSON") from exc


def fetch_parallel(
    urls: list[str],
    *,
    referer: str | None = None,
    workers: int = 8,
    timeout: float = 30.0,
) -> list[str | None]:
    """Загружает страницы параллельно; ошибки отдельных страниц не роняют пачку."""
    if not urls:
        return []
    headers = dict(DEFAULT_HEADERS)
    if referer:
        headers["Referer"] = referer
    results: list[str | None] = [None] * len(urls)
    with httpx.Client(headers=headers, timeout=timeout, follow_redirects=True) as client:
        def load(url: str) -> str | None:
            try:
                response = client.get(url)
                if response.status_code == 200:
                    return response.text
            except httpx.HTTPError:
                return None
            return None

        with ThreadPoolExecutor(max_workers=max(1, min(workers, len(urls)))) as executor:
            for index, content in enumerate(executor.map(load, urls)):
                results[index] = content
    return results


def parse_nuxt_data(html_text: str) -> Any:
    """Разворачивает devalue-формат из <script id="__NUXT_DATA__">."""
    soup = BeautifulSoup(html_text, "html.parser")
    script = soup.find("script", id="__NUXT_DATA__")
    if script is None or not script.string:
        return None
    try:
        arr = json.loads(script.string)
    except ValueError:
        return None
    if not isinstance(arr, list) or not arr:
        return None

    def resolve(value: Any, depth: int = 0) -> Any:
        if depth > 45:
            return None
        if isinstance(value, int) and 0 <= value < len(arr):
            target = arr[value]
            if isinstance(target, (dict, list)):
                # Циклические/повторные ссылки в devalue-формате допустимы.
                return resolve(target, depth + 1)
            return target
        if isinstance(value, list):
            tag = value[0] if value else None
            if tag in ("ShallowReactive", "Reactive", "Ref", "ShallowRef", "EmptyRef", "EmptyShallowRef") and len(value) > 1:
                return resolve(value[1], depth + 1)
            if tag == "Set":
                return [resolve(item, depth + 1) for item in value[1:]]
            if tag == "Map":
                return {
                    str(resolve(value[i], depth + 1)): resolve(value[i + 1], depth + 1)
                    for i in range(1, len(value) - 1, 2)
                }
            if tag in ("Date", "BigInt", "RegExp", "NuxtError"):
                return str(value[1]) if len(value) > 1 else None
            return [resolve(item, depth + 1) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item, depth + 1) for key, item in value.items()}
        return value

    # Корневой элемент — обычно ["ShallowReactive", {...}].
    return resolve(arr[0])


def find_nested(value: Any, predicate: Callable[[Any], bool], depth: int = 0) -> Any:
    if depth > 20:
        return None
    if predicate(value):
        return value
    if isinstance(value, dict):
        for item in value.values():
            found = find_nested(item, predicate, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, list):
        for item in value:
            found = find_nested(item, predicate, depth + 1)
            if found is not None:
                return found
    return None


class TtlCache:
    """Небольшой потокобезопасный кэш для тяжёлых каталогов площадок."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[float, Any]] = {}
        self._lock = Lock()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def get(self, key: str) -> Any | None:
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None or entry[0] <= now:
                return None
            return copy.deepcopy(entry[1])

    def set(self, key: str, value: Any, ttl: float) -> None:
        with self._lock:
            self._entries[key] = (time.monotonic() + ttl, copy.deepcopy(value))

    def get_or_load(self, key: str, ttl: float, refresh: bool, loader: Callable[[], Any]) -> Any:
        if not refresh:
            cached = self.get(key)
            if cached is not None:
                return cached
        value = loader()
        self.set(key, value, ttl)
        return copy.deepcopy(value)


def sort_feed_items(items: list[dict[str, Any]], sort: str, default: str = "latest") -> None:
    mode = (sort or default or "").strip().lower()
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
    elif mode == "latest":
        items.sort(
            key=lambda item: (item.get("updated_at") or "", item.get("aired_on") or "", item.get("title") or ""),
            reverse=True,
        )


def make_item(
    *,
    source: str,
    source_name: str,
    external_id: str,
    title: str,
    url: str,
    cover_url: str | None = None,
    description: str | None = None,
    genres: list[str] | None = None,
    genre_ids: list[str] | None = None,
    kind: str = "manga",
    status: str = "ongoing",
    status_name: str = "Выходит",
    aired_on: str | None = None,
    released_on: str | None = None,
    added_at: str | None = None,
    updated_at: str | None = None,
    chapters: int | None = None,
    volumes: int | None = None,
    publisher: str | None = None,
    author: str | None = None,
    next_update: str | None = None,
    next_update_date: str | None = None,
    rank: int | None = None,
    day: str | None = None,
) -> dict[str, Any]:
    genres = genres or []
    return {
        "id": f"{source}:{external_id}",
        "source": source,
        "source_name": source_name,
        "external_id": external_id,
        "title": title,
        "title_original": title,
        "title_ru": None,
        "title_native": None,
        "url": url,
        "cover_url": cover_url,
        "description": description,
        "genres": genres,
        "genre_ids": genre_ids or genres,
        "kind": kind,
        "kind_name": {"manga": "Манга", "one_shot": "Ваншот"}.get(kind, kind),
        "status": status,
        "status_name": status_name,
        "score": None,
        "year": int(aired_on[:4]) if aired_on and aired_on[:4].isdigit() else None,
        "aired_on": aired_on,
        "released_on": released_on,
        "added_at": added_at,
        "updated_at": updated_at,
        "chapters": chapters,
        "volumes": volumes,
        "publisher": publisher,
        "author": author,
        "original_language": "ja",
        "next_update": next_update,
        "next_update_date": next_update_date,
        "rank": rank,
        "day": day,
    }


DAY_OPTIONS = [
    {"id": "monday", "name": "Понедельник"},
    {"id": "tuesday", "name": "Вторник"},
    {"id": "wednesday", "name": "Среда"},
    {"id": "thursday", "name": "Четверг"},
    {"id": "friday", "name": "Пятница"},
    {"id": "saturday", "name": "Суббота"},
    {"id": "sunday", "name": "Воскресенье"},
]
DAY_SLUGS = {item["id"] for item in DAY_OPTIONS}

_JP_WEEKDAY_TO_DAY = {
    "月": "monday",
    "火": "tuesday",
    "水": "wednesday",
    "木": "thursday",
    "金": "friday",
    "土": "saturday",
    "日": "sunday",
}


def parse_weekday(text: Any) -> str | None:
    """Возвращает slug дня недели из японской подписи вида '木曜更新'."""
    if not text:
        return None
    value = str(text)
    for jp, slug in _JP_WEEKDAY_TO_DAY.items():
        if f"{jp}曜" in value:
            return slug
    for slug in DAY_SLUGS:
        if slug in value.lower():
            return slug
    return None
