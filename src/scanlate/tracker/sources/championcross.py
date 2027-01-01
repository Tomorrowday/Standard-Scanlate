from __future__ import annotations

import re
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

BASE_URL = "https://championcross.jp"
GEO_BLOCK_MESSAGE = (
    "Champion Cross ограничивает доступ с не-японских IP (HTTP 403). "
    "Проверка и скачивание возможны только с японского IP."
)


def extract_series_hash(url: str) -> str | None:
    match = re.search(r"/series/([0-9a-zA-Z]+)", urlsplit(url).path)
    return match.group(1) if match else None


def parse_episode_items(soup: BeautifulSoup) -> list[ReleaseInfo]:
    releases: list[ReleaseInfo] = []
    for anchor in soup.select("a.series-eplist-item-link[href*='/episodes/']"):
        href = str(anchor.get("href") or "")
        episode_hash = href.rstrip("/").rsplit("/", 1)[-1]
        if not episode_hash:
            continue
        title_el = anchor.select_one(".series-eplist-item-h-text")
        if title_el is not None:
            label = normalize_chapter_label(title_el.get_text(" ", strip=True))
        else:
            image = anchor.select_one("img[alt]")
            label = normalize_chapter_label(str(image.get("alt") or "")) if image else ""
        if not label:
            continue
        date_el = anchor.select_one(".series-eplist-item-meta-date")
        published = parse_slash_date(date_el.get_text(" ", strip=True)) if date_el else None
        text = anchor.get_text(" ", strip=True)
        if anchor.select_one(".series-eplist-item-access-paid"):
            access = "locked"
        elif "無料" in text or anchor.select_one(".series-eplist-item-access-free"):
            access = "free"
        elif anchor.select_one(".series-eplist-item-access"):
            access = "locked"
        else:
            access = "unknown"
        number = parse_chapter_number(label)
        releases.append(
            ReleaseInfo(
                external_id=episode_hash,
                number=number,
                label=label,
                title=None,
                url=urljoin(BASE_URL, href),
                published_at=published,
                access_status=access,
                kind="regular" if number is not None else "special",
            )
        )
    return releases


class ChampionCrossAdapter:
    """Champion Cross (Comici+) — читаем серверный HTML списка глав.

    Сайт отдаёт 403 с IP вне Японии; в этом случае показываем понятную ошибку.
    """

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        series_hash = extract_series_hash(source_url)
        if not series_hash:
            raise SourceError("Укажите ссылку на страницу тайтла Champion Cross вида /series/<id>")

        with make_client(referer=BASE_URL + "/") as client:
            response = client.get(source_url)
            if response.status_code == 403:
                raise SourceError(GEO_BLOCK_MESSAGE)
            if response.status_code != 200:
                raise SourceError(f"Champion Cross вернул HTTP {response.status_code}")

            soup = BeautifulSoup(response.text, "html.parser")
            collected: dict[str, ReleaseInfo] = {}
            for release in parse_episode_items(soup):
                collected[release.external_id] = release

            page_numbers: set[int] = set()
            for link in soup.select(f"a[href^='/series/{series_hash}/']"):
                match = re.fullmatch(rf"/series/{re.escape(series_hash)}/(\d+)", str(link.get("href") or ""))
                if match:
                    page_numbers.add(int(match.group(1)))
            for page_number in sorted(page_numbers):
                page_url = f"{BASE_URL}/series/{series_hash}/{page_number}"
                page_response = client.get(page_url)
                if page_response.status_code == 403:
                    raise SourceError(GEO_BLOCK_MESSAGE)
                if page_response.status_code != 200:
                    continue
                page_soup = BeautifulSoup(page_response.text, "html.parser")
                for release in parse_episode_items(page_soup):
                    collected[release.external_id] = release

        today = jst_today()
        releases: list[ReleaseInfo] = []
        future: list[tuple] = []
        for release in collected.values():
            if release.published_at and release.published_at > today:
                future.append((release.published_at, release.label))
                continue
            releases.append(release)

        if not releases:
            raise SourceError("На странице Champion Cross не найдено ни одной вышедшей главы")
        resolve_release_numbers(releases)

        meta = SourceMetadata()
        og_title = soup.select_one('meta[property="og:title"]') or soup.select_one('meta[name="twitter:title"]')
        if og_title and og_title.get("content"):
            meta.title_original = clean_space(str(og_title.get("content"))) or None
        cover = soup.select_one('meta[property="og:image"]')
        if cover and cover.get("content"):
            meta.cover_url = str(cover.get("content"))
        desc = soup.select_one('meta[property="og:description"]') or soup.select_one('meta[name="description"]')
        if desc and desc.get("content"):
            text = clean_space(str(desc.get("content")))
            # В meta description Comici+ добавляет «<название> by <сайт>».
            text = re.sub(r"^.*?\s+by\s+チャンピオンクロス\s+", "", text)
            meta.description = text[:2000] or None
        schedule = soup.select_one(".series-h-pre-day")
        if schedule is not None:
            meta.update_schedule = clean_space(schedule.get_text(" ", strip=True)) or None
        if future:
            future.sort(key=lambda pair: pair[0])
            next_date, next_label = future[0]
            if next_date >= today:
                meta.next_release_date = next_date
                meta.next_release_announcement = (
                    f"Анонс: {next_label} — {next_date.strftime('%d.%m.%Y')}"
                )
        return CheckResult(releases=releases, metadata=meta)
