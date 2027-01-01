from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from ..parsing import (
    clean_space,
    jst_today,
    normalize_chapter_label,
    parse_chapter_number,
    parse_iso_to_jst_date,
)
from .base import (
    AdapterContext,
    CheckResult,
    ReleaseInfo,
    SourceError,
    SourceMetadata,
    resolve_release_numbers,
)
from .http import make_client

GIGAVIEWER_SITES = {
    "webry": ("https://www.sunday-webry.com", "Sunday Webry"),
    "kuragebunch": ("https://kuragebunch.com", "Kurage Bunch"),
    "comicdays": ("https://comic-days.com", "Comic DAYS"),
    "jumpplus": ("https://shonenjumpplus.com", "Shonen Jump+"),
    "tonarinoyj": ("https://tonarinoyj.jp", "Tonari no Young Jump"),
}


def site_origin(url: str) -> str:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        raise SourceError("Некорректная ссылка на источник")
    return f"{parts.scheme}://{parts.netloc}"


def parse_episode_page(html_text: str) -> tuple[dict[str, Any], dict[str, Any], BeautifulSoup]:
    """Возвращает (payload, readableProduct, soup) из HTML страницы главы GigaViewer."""
    soup = BeautifulSoup(html_text, "html.parser")
    script = soup.find("script", id="episode-json")
    payload: dict[str, Any] = {}
    if script is not None:
        raw = script.get("data-value") or script.string or ""
        if raw:
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, dict):
                    payload = parsed
            except ValueError:
                payload = {}
    readable = payload.get("readableProduct")
    if not isinstance(readable, dict):
        readable = {}
    return payload, readable, soup


def parse_gtm_episode(soup: BeautifulSoup) -> dict[str, Any]:
    holder = soup.find(attrs={"data-gtm-data-layer": True})
    if holder is None:
        return {}
    raw = holder.get("data-gtm-data-layer") or ""
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if isinstance(data, dict) and isinstance(data.get("episode"), dict):
        return data["episode"]
    return {}


def _extract_series_info(
    payload: dict[str, Any], readable: dict[str, Any], soup: BeautifulSoup, source_url: str
) -> tuple[str, str | None, str | None]:
    gtm = parse_gtm_episode(soup)
    series = readable.get("series") if isinstance(readable.get("series"), dict) else {}
    series_id = str(series.get("id") or gtm.get("series_id") or "")
    if not series_id:
        # На странице тайтла в GigaViewer обычно нет episode-json, но иногда
        # aggregate id указан в разметке.
        el = soup.find(attrs={"data-aggregate-id": True})
        if el is not None:
            series_id = str(el.get("data-aggregate-id") or "")
    series_title = clean_space(series.get("title") or gtm.get("series_title") or "") or None
    thumbnail = series.get("thumbnailUri")
    if not isinstance(thumbnail, str) or not thumbnail:
        thumbnail = None
    return series_id, series_title, thumbnail


def _pagination_limit(
    client: Any, origin: str, series_id: str, episode_id: str, source_url: str
) -> int:
    """Возвращает размер страницы списка глав из API ридера.

    Новые площадки GigaViewer отдают в ``pagination_readable_products`` только
    ``limit``, совпадающий с ``per_page`` из информации о пагинации (обычно
    100), иначе отвечают HTTP 400. Для старых площадок без этого эндпоинта
    оставляем прежний лимит 50.
    """
    params: dict[str, Any] = {"type": "episode", "aggregate_id": series_id}
    if episode_id:
        params["readable_product_id"] = episode_id
    try:
        response = client.get(
            f"{origin}/api/viewer/readable_product_pagination_information",
            params=params,
            headers={"Accept": "application/json", "Referer": source_url},
        )
    except Exception:  # noqa: BLE001 - для старых площадок эндпоинта может не быть
        return 50
    if response.status_code != 200:
        return 50
    try:
        data = response.json()
    except ValueError:
        return 50
    if not isinstance(data, dict):
        return 50
    try:
        per_page = int(data.get("per_page") or 0)
    except (TypeError, ValueError):
        return 50
    if 0 < per_page <= 200:
        return per_page
    return 50


def _episode_access(item: dict[str, Any]) -> str:
    purchase = item.get("purchase_info") if isinstance(item.get("purchase_info"), dict) else {}
    status = item.get("status") if isinstance(item.get("status"), dict) else {}
    status_label = str(status.get("label") or "")
    if (
        status_label in ("unpublished", "private")
        or status.get("type") == "private"
        or purchase.get("unavailable")
    ):
        return "expired"
    if purchase.get("is_free"):
        return "free"
    if purchase.get("can_read") and not (
        purchase.get("purchasable")
        or purchase.get("rentable_via_point")
        or purchase.get("rentable_via_ticket")
    ):
        return "free"
    if (
        purchase.get("purchasable")
        or purchase.get("rentable_via_point")
        or purchase.get("rentable_via_ticket")
        or purchase.get("paid_point_only")
        or not purchase.get("can_read")
    ):
        return "locked"
    return "unknown"


class GigaViewerAdapter:
    """Адаптер площадок на GigaViewer (Sunday Webry, Kurage Bunch и др.).

    Ссылка на тайтл — это страница любой его главы /episode/<id>: из неё
    извлекается series_id, после чего список глав отдаёт JSON API ридера.
    """

    def __init__(self, site_code: str | None = None):
        self.site_code = site_code
        self.site_name = GIGAVIEWER_SITES.get(site_code or "", (None, "GigaViewer"))[1]

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        origin = site_origin(source_url)
        with make_client(referer=origin + "/") as client:
            response = client.get(source_url)
            if response.status_code == 403:
                raise SourceError(
                    f"{self.site_name} вернул HTTP 403 (доступ ограничен, возможно, только с японского IP)"
                )
            if response.status_code != 200:
                raise SourceError(f"{self.site_name} вернул HTTP {response.status_code}")

            html_text = response.text
            payload, readable, soup = parse_episode_page(html_text)
            series_id, series_title, thumbnail = _extract_series_info(
                payload, readable, soup, source_url
            )
            if not series_id:
                raise SourceError(
                    f"Не удалось определить тайтл на {self.site_name}. "
                    "Укажите ссылку на любую главу вида /episode/<id>."
                )

            episode_id = str(readable.get("id") or "")
            if not episode_id:
                path = urlsplit(source_url).path
                if "/episode/" in path:
                    episode_id = path.rstrip("/").rsplit("/", 1)[-1]

            items: list[dict[str, Any]] = []
            seen: set[str] = set()
            offset = 0
            limit = _pagination_limit(client, origin, series_id, episode_id, source_url)
            while offset < 2000:
                params: dict[str, Any] = {
                    "type": "episode",
                    "aggregate_id": series_id,
                    "offset": offset,
                    "limit": limit,
                    "sort_order": "desc",
                    "is_guest": "1",
                }
                if episode_id:
                    params["readable_product_id"] = episode_id
                api_response = client.get(
                    f"{origin}/api/viewer/pagination_readable_products",
                    params=params,
                    headers={"Accept": "application/json", "Referer": source_url},
                )
                if api_response.status_code != 200:
                    raise SourceError(
                        f"{self.site_name}: API списка глав вернул HTTP {api_response.status_code}"
                    )
                try:
                    api_data = api_response.json()
                except ValueError as exc:
                    raise SourceError(f"{self.site_name}: API списка глав вернул не JSON") from exc
                if isinstance(api_data, dict):
                    api_data = (
                        api_data.get("readable_products")
                        or api_data.get("episodes")
                        or api_data.get("items")
                        or []
                    )
                if not isinstance(api_data, list):
                    break
                new_count = 0
                for item in api_data:
                    if not isinstance(item, dict):
                        continue
                    item_id = str(item.get("readable_product_id") or "")
                    if not item_id or item_id in seen:
                        continue
                    seen.add(item_id)
                    items.append(item)
                    new_count += 1
                if len(api_data) < limit or new_count == 0:
                    break
                offset += limit

        if not items:
            raise SourceError(f"{self.site_name} не вернул список глав")

        today = jst_today()
        releases: list[ReleaseInfo] = []
        future: list[tuple[date, str]] = []
        for item in items:
            item_id = str(item.get("readable_product_id") or "")
            label = normalize_chapter_label(str(item.get("title") or ""))
            if not item_id or not label:
                continue
            published = parse_iso_to_jst_date(item.get("display_open_at"))
            if published and published > today:
                future.append((published, label))
                continue
            number = parse_chapter_number(label)
            releases.append(
                ReleaseInfo(
                    external_id=item_id,
                    number=number,
                    label=label,
                    title=None,
                    url=str(item.get("viewer_uri") or f"{origin}/episode/{item_id}"),
                    published_at=published,
                    access_status=_episode_access(item),
                    kind="regular" if number is not None else "special",
                )
            )

        if not releases:
            raise SourceError(f"На {self.site_name} не найдено ни одной вышедшей главы")
        resolve_release_numbers(releases)

        meta = SourceMetadata(title_original=series_title)
        cover_meta = soup.select_one('meta[property="og:image"]')
        if cover_meta and cover_meta.get("content"):
            meta.cover_url = str(cover_meta.get("content"))
        elif thumbnail:
            meta.cover_url = thumbnail
        desc_meta = soup.select_one('meta[property="og:description"]') or soup.select_one(
            'meta[name="description"]'
        )
        if desc_meta and desc_meta.get("content"):
            description = clean_space(str(desc_meta.get("content")))
            schedule_match = re.match(r"^\s*[<＜]([^>＞]+)[>＞]\s*", description)
            if schedule_match:
                schedule = clean_space(schedule_match.group(1))
                description = description[schedule_match.end() :].strip()
                if schedule and any(word in schedule for word in ("更新", "配信", "掲載")):
                    meta.update_schedule = schedule
            meta.description = description[:2000] or None
        if future:
            future.sort(key=lambda pair: pair[0])
            next_date, next_label = future[0]
            if next_date >= today:
                meta.next_release_date = next_date
                meta.next_release_announcement = (
                    f"Анонс: {next_label} — {next_date.strftime('%d.%m.%Y')}"
                )

        return CheckResult(releases=releases, metadata=meta)


@dataclass
class EpisodePageData:
    pages: list[str]
    is_public: bool
    has_purchased: bool
    title: str | None = None
