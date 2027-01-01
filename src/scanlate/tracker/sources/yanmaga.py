from __future__ import annotations

import hashlib
import json
import re
import time
from datetime import date
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from ..parsing import (
    clean_space,
    jst_today,
    normalize_chapter_label,
    parse_chapter_number,
    parse_slash_date,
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


def _external_id(url: str) -> str:
    parts = urlsplit(url)
    segments = [segment for segment in parts.path.split("/") if segment]
    if len(segments) >= 3:
        return segments[-1]
    return hashlib.sha1(url.encode("utf-8")).hexdigest()[:16]


def _episode_access(item: Any, text: str) -> str:
    """Определяет доступность главы по разметке цены YanMaga.

    Кампания «90 → 無料» (mod-episode-campaign) — это глава, временно
    открытая для бесплатного чтения, поэтому считаем её бесплатной.
    «初回無料» (by_first_time) и «無料» по ожиданию (by_wait) требуют
    входа/билета/ожидания — такие главы считаем закрытыми.
    """
    price = item.select_one(".mod-episode-price") or item
    if price.select_one(".by_first_time, .by_wait"):
        return "locked"
    if price.select_one(".mod-episode-campaign"):
        return "free"
    if price.select_one(".mod-episode-point--free"):
        return "free"
    if price.select_one(".mod-episode-point--normal, .mod-icon-point"):
        return "locked"
    is_free = item.get("data-is-free")
    if is_free is not None:
        return "free" if str(is_free).lower() == "true" else "locked"
    if "無料" in text:
        return "free"
    if any(word in text for word in ("ポイント", "コイン", "購入", "有料")):
        return "locked"
    return "unknown"


class YanMagaAdapter:
    """YanMaga Web: список глав и анонс следующей есть прямо в HTML."""

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        with make_client(referer="https://yanmaga.jp/") as client:
            response = client.get(source_url)
        if response.status_code != 200:
            raise SourceError(f"YanMaga вернул HTTP {response.status_code}")

        soup = BeautifulSoup(response.text, "html.parser")
        items = soup.select("li.mod-episode-item")
        if not items:
            raise SourceError("На странице YanMaga не найден список глав")

        # В HTML приходят только первые/последние 5 глав. Остальные отдаёт
        # фрагмент /episodes?offset=...&limit=...&sort=older (обычно 1 запрос).
        count_el = soup.select_one(".mod-episode [data-count]")
        current_el = soup.select_one(".mod-episode [data-num]")
        if count_el is not None:
            try:
                total_count = int(count_el.get("data-count") or 0)
                offset = int(current_el.get("data-num") or 5) if current_el is not None else 5
            except ValueError:
                total_count, offset = 0, 0
            if total_count > len(items) and total_count > offset:
                try:
                    with make_client(referer=source_url) as client:
                        fragment_response = client.get(
                            source_url.rstrip("/") + "/episodes",
                            params={
                                "offset": offset,
                                "limit": min(total_count - offset + 5, 500),
                                "sort": "older",
                                "cb": int(time.time() * 1000),
                            },
                            headers={"X-Requested-With": "XMLHttpRequest"},
                        )
                    if fragment_response.status_code == 200:
                        fragments = re.findall(
                            r"insertAdjacentHTML\('beforeend',\s*\"((?:[^\"\\]|\\.)*)\"\)",
                            fragment_response.text,
                        )
                        extra_html = "".join(json.loads('"' + part + '"') for part in fragments)
                        if extra_html:
                            extra_soup = BeautifulSoup(extra_html, "html.parser")
                            seen_urls = {item.get("data-original-url") for item in items}
                            for extra in extra_soup.select("li.mod-episode-item"):
                                key = extra.get("data-original-url")
                                if key and key not in seen_urls:
                                    seen_urls.add(key)
                                    items.append(extra)
                except Exception:
                    # Неполный список лучше, чем отсутствие мониторинга: свежие главы есть в основном HTML.
                    pass

        today = jst_today()
        releases: list[ReleaseInfo] = []
        future_candidates: list[tuple[date, str]] = []

        for item in items:
            time_el = item.find("time")
            date_text = time_el.get_text(" ", strip=True) if time_el else ""
            published = parse_slash_date(date_text)
            raw_title = item.get("data-episode-title") or ""
            if not raw_title:
                title_el = item.select_one(".mod-episode-title")
                raw_title = title_el.get_text(" ", strip=True) if title_el else ""
            label = normalize_chapter_label(raw_title)
            if not label:
                continue

            anchor = item.select_one("a.mod-episode-link[href]") or item.select_one("a[href]")
            href = anchor.get("href") if anchor else None
            href = href or item.get("data-original-url")
            if not href:
                continue
            url = urljoin("https://yanmaga.jp/", href)

            text = item.get_text(" ", strip=True)
            is_unreleased = ("次回公開" in text) or bool(published and published > today)
            if published is None and time_el and "publication" in " ".join(time_el.get("class", [])) and date_text:
                inferred = parse_slash_date(date_text)
                published = inferred
            if is_unreleased or (published and published > today):
                if published:
                    future_candidates.append((published, label))
                continue

            number = parse_chapter_number(label)
            access = _episode_access(item, text)

            releases.append(
                ReleaseInfo(
                    external_id=_external_id(url),
                    number=number,
                    label=label,
                    title=None,
                    url=url,
                    published_at=published,
                    access_status=access,
                    kind="regular" if number is not None else "special",
                )
            )

        if not releases:
            raise SourceError("На странице YanMaga не найдено ни одной вышедшей главы")
        resolve_release_numbers(releases)

        meta = SourceMetadata()
        cover = soup.select_one('meta[property="og:image"]')
        if cover and cover.get("content"):
            meta.cover_url = urljoin(source_url, cover["content"])
        desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
        if desc and desc.get("content"):
            meta.description = clean_space(desc["content"])[:2000] or None

        schedule_el = soup.select_one(".detailv2-link-note-weekly")
        if schedule_el:
            meta.update_schedule = clean_space(schedule_el.get_text(" ", strip=True)) or None

        next_el = soup.select_one(".detailv2-link-note-next")
        if next_el:
            next_date = parse_slash_date(next_el.get_text(" ", strip=True))
            if next_date and next_date >= today:
                meta.next_release_date = next_date
                meta.next_release_announcement = clean_space(next_el.get_text(" ", strip=True)) or None

        if future_candidates:
            future_candidates.sort(key=lambda pair: pair[0])
            date_value, label = future_candidates[0]
            if meta.next_release_date is None or date_value < meta.next_release_date:
                meta.next_release_date = date_value
            meta.next_release_announcement = f"Анонс: {label} — {date_value.strftime('%d.%m.%Y')}"

        return CheckResult(releases=releases, metadata=meta)
