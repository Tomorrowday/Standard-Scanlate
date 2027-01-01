from __future__ import annotations

import copy
import time
from datetime import datetime, timezone
from threading import Lock
from typing import Any, Callable

from . import comicdays, comicwalker, jumpplus, kuragebunch, nicovideo, pocket, sixb, tonarinoyj, webry, yanmaga
from .common import ProviderError

FEED_CACHE_TTL = 600.0
GENRES_CACHE_TTL = 24 * 60 * 60.0
SORT_OPTIONS = ("", "ranking", "latest", "newest")

SOURCES = [
    {
        "id": "yanmaga",
        "name": "YanMaga",
        "description": "ヤンマガWeb: все тайтлы сайта, рейтинги по жанрам, расписание по дням недели, старт и последняя глава.",
        "site_url": yanmaga.SITE_BASE,
        "feeds": yanmaga.FEEDS,
        "kinds": yanmaga.KINDS,
        "days": yanmaga.DAYS,
    },
    {
        "id": "comicdays",
        "name": "Comic DAYS",
        "description": "コミックDAYS: рейтинги, все сериалы по дням недели, ваншоты и работы新人, даты выхода и число глав.",
        "site_url": comicdays.SITE_BASE,
        "feeds": comicdays.FEEDS,
        "kinds": comicdays.KINDS,
        "days": comicdays.DAYS,
    },
    {
        "id": "comicwalker",
        "name": "КадоКоми (ComicWalker)",
        "description": "KADOKAWA: официальный список новых сериалов с жанрами, поджанрами и тегами.",
        "site_url": comicwalker.SITE_BASE,
        "feeds": comicwalker.FEEDS,
        "kinds": comicwalker.KINDS,
    },
    {
        "id": "pocket",
        "name": "Magazine Pocket",
        "description": "少年マガジン公式: новые тайтлы с жанрами и датой следующего обновления.",
        "site_url": pocket.SITE_BASE,
        "feeds": pocket.FEEDS,
        "kinds": pocket.KINDS,
    },
    {
        "id": "kuragebunch",
        "name": "Kurage Bunch",
        "description": "新潮社: свежие новые сериалы с анонсами следующего эпизода.",
        "site_url": kuragebunch.SITE_BASE,
        "feeds": kuragebunch.FEEDS,
        "kinds": kuragebunch.KINDS,
    },
    {
        "id": "nicovideo",
        "name": "NicoNico Manga",
        "description": "ニコニコ漫画: новые работы с категориями, описанием и датой старта.",
        "site_url": nicovideo.SITE_BASE,
        "feeds": nicovideo.FEEDS,
        "kinds": nicovideo.KINDS,
    },
    {
        "id": "webry",
        "name": "Sunday Webry",
        "description": "サンデーうぇぶり (小学館): все тайтлы с расписанием по дням недели, новинки и рейтинг.",
        "site_url": webry.SITE_BASE,
        "feeds": webry.FEEDS,
        "kinds": webry.KINDS,
        "days": webry.DAYS,
    },
    {
        "id": "6b",
        "name": "6B Manga",
        "description": "6B: новые серии и ваншоты, популярное с главной, расписание по дням недели и поиск.",
        "site_url": sixb.SITE_BASE,
        "feeds": sixb.FEEDS,
        "kinds": sixb.KINDS,
        "days": sixb.DAYS,
    },
    {
        "id": "jumpplus",
        "name": "Shonen Jump+",
        "description": "少年ジャンプ＋: новые тайтлы, рейтинг, расписание по дням недели, ваншоты и завершённые серии.",
        "site_url": jumpplus.SITE_BASE,
        "feeds": jumpplus.FEEDS,
        "kinds": jumpplus.KINDS,
        "days": jumpplus.DAYS,
    },
    {
        "id": "tonarinoyj",
        "name": "Tonari no Young Jump",
        "description": "となりのヤングジャンプ: новые тайтлы, рейтинг, все серии, ваншоты и завершённые работы.",
        "site_url": tonarinoyj.SITE_BASE,
        "feeds": tonarinoyj.FEEDS,
        "kinds": tonarinoyj.KINDS,
    },
]

_SOURCE_MAP = {source["id"]: source for source in SOURCES}
_PROVIDERS = {
    "yanmaga": yanmaga,
    "comicdays": comicdays,
    "comicwalker": comicwalker,
    "pocket": pocket,
    "kuragebunch": kuragebunch,
    "nicovideo": nicovideo,
    "webry": webry,
    "6b": sixb,
    "jumpplus": jumpplus,
    "tonarinoyj": tonarinoyj,
}

_cache: dict[str, tuple[float, Any]] = {}
_cache_lock = Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cached(key: str, ttl: float, refresh: bool, loader: Callable[[], Any]) -> tuple[Any, bool]:
    now = time.monotonic()
    with _cache_lock:
        entry = _cache.get(key)
        if entry is not None and not refresh and entry[0] > now:
            return copy.deepcopy(entry[1]), True
    value = loader()
    with _cache_lock:
        if len(_cache) > 300:
            stale = [name for name, (expires, _) in _cache.items() if expires <= now]
            for name in stale:
                _cache.pop(name, None)
            if len(_cache) > 300:
                _cache.clear()
        _cache[key] = (now + ttl, copy.deepcopy(value))
    return value, False


def clear_cache() -> None:
    with _cache_lock:
        _cache.clear()
    # Сбрасываем и внутренние кэши каталогов площадок.
    for module_name in (
        "yanmaga",
        "comicdays",
        "comicwalker",
        "pocket",
        "kuragebunch",
        "nicovideo",
        "webry",
        "6b",
        "jumpplus",
        "tonarinoyj",
    ):
        module = _PROVIDERS.get(module_name)
        cache = getattr(module, "CACHE", None) if module is not None else None
        if cache is not None:
            cache.clear()


def _provider(source: str):
    try:
        return _PROVIDERS[source]
    except KeyError as exc:
        raise ValueError(f"Неизвестный источник: {source}") from exc


def discovery_meta() -> dict[str, Any]:
    return {"sources": SOURCES}


def discovery_genres(source: str, *, refresh: bool = False) -> list[dict[str, Any]]:
    provider = _provider(source)
    key = f"genres:{source}"

    def loader() -> list[dict[str, Any]]:
        try:
            return provider.fetch_genres(refresh=refresh)
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Не удалось загрузить жанры {source}: {exc}") from exc

    data, _ = _cached(key, GENRES_CACHE_TTL, refresh, loader)
    return data


def discovery_feed(
    source: str,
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
    provider = _provider(source)
    feed_defs = {item["id"]: item["name"] for item in provider.FEEDS}
    feed = feed or next(iter(feed_defs))
    if feed not in feed_defs:
        raise ValueError(f"Неизвестная лента источника {source}: {feed}")
    genre = (genre or "").strip()
    kind = (kind or "").strip()
    if kind and kind not in {item["value"] for item in provider.KINDS}:
        raise ValueError(f"Неизвестный тип тайтла источника {source}: {kind}")
    sort = (sort or "").strip().lower()
    if sort not in SORT_OPTIONS:
        raise ValueError(f"Неизвестная сортировка источника {source}: {sort}")
    day = (day or "").strip().lower()
    allowed_days = {item["id"] for item in getattr(provider, "DAYS", [])}
    if day and allowed_days and day not in allowed_days:
        raise ValueError(f"Неизвестный день недели источника {source}: {day}")
    query = (query or "").strip()
    page = max(1, int(page))
    limit = max(1, min(int(limit), 60))
    key = f"feed:{source}:{feed}:{genre}:{kind}:{query.casefold()}:{page}:{limit}:{sort}:{day}"

    def loader() -> dict[str, Any]:
        try:
            payload = provider.fetch_feed(
                feed,
                genre=genre,
                kind=kind,
                query=query,
                page=page,
                limit=limit,
                refresh=refresh,
                sort=sort,
                day=day,
            )
        except ProviderError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"Не удалось получить ленту {source}: {exc}") from exc
        return {
            "source": source,
            "source_name": _SOURCE_MAP[source]["name"],
            "feed": feed,
            "feed_name": feed_defs[feed],
            "items": payload.get("items") or [],
            "page": payload.get("page", page),
            "limit": payload.get("limit", limit),
            "total": payload.get("total"),
            "has_more": bool(payload.get("has_more")),
            "fetched_at": _now_iso(),
        }

    data, from_cache = _cached(key, FEED_CACHE_TTL, refresh, loader)
    data["cached"] = from_cache
    return data
