from __future__ import annotations

import re
import unicodedata
from datetime import date, timedelta
from urllib.parse import urljoin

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
from .browser import goto_with_retry


def _relative_date(text: str, today: date) -> date | None:
    explicit = parse_slash_date(text)
    if explicit:
        return explicit
    if "今日" in text or "時間前" in text or "分前" in text or "たった今" in text:
        return today
    if "昨日" in text:
        return today - timedelta(days=1)
    match = re.search(r"(\d+)\s*日前", text)
    if match:
        return today - timedelta(days=int(match.group(1)))
    match = re.search(r"(\d+)\s*週間前", text)
    if match:
        return today - timedelta(weeks=int(match.group(1)))
    return None


class NicoVideoAdapter:
    """NicoNico Manga: список глав рендерится на клиенте, поэтому используем Playwright."""

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        with context.browser() as browser:
            page = browser.pages[0] if browser.pages else browser.new_page()
            goto_with_retry(page, source_url)
            try:
                page.wait_for_selector('a[href*="/watch/"]', timeout=20_000)
            except Exception:
                pass
            page.wait_for_timeout(3500)

            anchors = page.evaluate(
                """() => Array.from(document.querySelectorAll('a[href]'))
                    .map(a => ({ href: a.getAttribute('href'), text: (a.innerText || '').replace(/\\s+/g, ' ').trim() }))
                    .filter(x => x.href && /\\/watch\\/(?:mg)?\\d+/.test(x.href))"""
            )
            document_title = page.title()
            body_text = page.locator("body").inner_text()
            cover = None
            try:
                cover = page.locator('meta[property="og:image"]').first.get_attribute("content", timeout=1500)
            except Exception:
                pass

        if not anchors:
            raise SourceError("На странице NicoNico Manga не найдены главы (возможно, требуется вход)")

        grouped: dict[str, dict[str, str]] = {}
        for anchor in anchors:
            href = str(anchor.get("href") or "")
            text = clean_space(anchor.get("text") or "")
            match = re.search(r"/watch/(?:mg)?(\d+)", href)
            if not match:
                continue
            episode_id = match.group(1)

            def score(item: dict[str, str]) -> int:
                value = item.get("text", "")
                return (
                    (5 if "ページ" in value else 0)
                    + (5 if "話" in value else 0)
                    + (2 if "無料" in value else 0)
                    + (1 if "コイン" in value else 0)
                    + min(len(value), 40) / 40
                )

            candidate = {"href": href, "text": text}
            current = grouped.get(episode_id)
            if current is None or score(candidate) > score(current):
                grouped[episode_id] = candidate

        today = jst_today()
        releases: list[ReleaseInfo] = []
        for episode_id, item in grouped.items():
            href = item["href"].split("?")[0]
            text = unicodedata.normalize("NFKC", item["text"])
            if not text:
                continue

            label_match = re.search(r"第\s*\d+(?:\.\d+)?\s*話", text) or re.search(r"第\s*[^\s]+\s*話", text)
            label = normalize_chapter_label(label_match.group(0)) if label_match else normalize_chapter_label(text)[:120]
            number = parse_chapter_number(label) if label_match else parse_chapter_number(text)
            if number is None and label_match is None:
                # Длинная строка с ценой/датой — не название главы.
                label = "Спецвыпуск"
            kind = "regular" if number is not None else "special"

            if "無料" in text and "コイン" not in text:
                access = "free"
            elif any(word in text for word in ("コイン", "購入", "先読み", "ポイント")):
                access = "locked"
            elif "無料" in text:
                access = "free"
            else:
                access = "unknown"

            releases.append(
                ReleaseInfo(
                    external_id=episode_id,
                    number=number,
                    label=label,
                    title=None,
                    url=urljoin("https://sp.manga.nicovideo.jp/", href),
                    published_at=_relative_date(text, today),
                    access_status=access,
                    kind=kind,
                )
            )

        if not releases:
            raise SourceError("Не удалось разобрать список глав NicoNico Manga")
        resolve_release_numbers(releases)

        series_title = clean_space(document_title.split(" / ")[0]) if document_title else None
        if series_title:
            series_title = re.sub(r"\s*[-|]\s*ニコニコ漫画\s*$", "", series_title)
        schedule = None
        for line in body_text.splitlines():
            line = clean_space(line)
            if 4 <= len(line) <= 60 and re.search(r"(毎週|隔週|月\s*\d+\s*回|毎日).{0,12}更新", line):
                schedule = line
                break

        return CheckResult(
            releases=releases,
            metadata=SourceMetadata(
                title_original=series_title,
                cover_url=cover,
                update_schedule=schedule,
            ),
        )
