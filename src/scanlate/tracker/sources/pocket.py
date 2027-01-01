from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from ..parsing import (
    clean_space,
    infer_upcoming_month_day,
    jst_today,
    normalize_chapter_label,
    parse_chapter_number,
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

MORE_BUTTON_JS = """() => {
    const buttons = Array.from(document.querySelectorAll('button.p-episode__more-btn'))
        .filter(el => el.offsetParent !== null);
    if (!buttons.length) return false;
    buttons[buttons.length - 1].click();
    return true;
}"""


def _parse_start_time(value: Any) -> date | None:
    if not value:
        return None
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", str(value))
    if not match:
        return None
    try:
        return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None


def _nuxt_meta(flat: Any) -> dict[str, str]:
    if not isinstance(flat, list):
        return {}
    result: dict[str, str] = {}
    for entry in flat:
        if not isinstance(entry, dict):
            continue
        if "title_name" not in entry or "next_updated_text" not in entry:
            continue

        def text(key: str) -> str | None:
            index = entry.get(key)
            if isinstance(index, int) and 0 <= index < len(flat) and isinstance(flat[index], str):
                return flat[index]
            return None

        for key in (
            "title_name",
            "next_updated_text",
            "new_episode_update_cycle_text",
            "thumbnail_rect_image_url",
            "introduction_text",
        ):
            value = text(key)
            if value:
                result[key] = value
        if result:
            break
    return result


def _episode_access(item: dict[str, Any]) -> str:
    """Бесплатна только глава без платных баллов и без аренды по билету."""
    try:
        point = int(item.get("point") or 0)
        bonus_point = int(item.get("bonus_point") or 0)
        ticket_rental = int(item.get("ticket_rental_enabled") or 0)
    except (TypeError, ValueError):
        return "unknown"
    if point > 0 or bonus_point > 0 or ticket_rental == 1:
        return "locked"
    return "free"


class PocketAdapter:
    """Magazine Pocket: список глав подгружается через API ридера, читаем его из Playwright."""

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        match = re.search(r"/title/(\d+)", source_url)
        title_id = match.group(1) if match else ""
        list_responses: list[Any] = []
        with context.browser() as browser:
            page = browser.pages[0] if browser.pages else browser.new_page()

            def on_response(response: Any) -> None:
                if "/episode/list" in response.url and response.request.method == "POST":
                    list_responses.append(response)

            page.on("response", on_response)
            goto_with_retry(page, source_url)

            # Ждём первичную загрузку списка глав (страница сама уводит на первую главу).
            for _ in range(20):
                page.wait_for_timeout(1000)
                if list_responses:
                    break
            page.wait_for_timeout(1500)

            # Раскрываем «もっと見る», пока кнопка видна и список растёт.
            previous_count = -1
            for _ in range(15):
                items_now = self._collect_items(list_responses, title_id)
                if len(items_now) == previous_count:
                    break
                previous_count = len(items_now)
                try:
                    clicked = page.evaluate(MORE_BUTTON_JS)
                except Exception:
                    clicked = False
                if not clicked:
                    break
                page.wait_for_timeout(2500)

            page.wait_for_timeout(800)
            # Тела ответов доступны только пока браузер открыт.
            items = self._collect_items(list_responses, title_id)
            nuxt_raw = page.evaluate(
                "() => { const el = document.getElementById('__NUXT_DATA__'); return el ? el.textContent : null; }"
            )
            page_title = page.title()
            meta_description = None
            try:
                meta_description = page.locator('meta[name="description"]').first.get_attribute("content", timeout=1000)
            except Exception:
                pass

        if not items:
            raise SourceError("Magazine Pocket не вернул список глав (возможно, изменился API или требуется вход)")

        meta_flat: Any = None
        if nuxt_raw:
            try:
                meta_flat = json.loads(nuxt_raw)
            except ValueError:
                meta_flat = None
        nuxt = _nuxt_meta(meta_flat)

        today = jst_today()
        releases: list[ReleaseInfo] = []
        future_dates: list[date] = []

        for item in sorted(items, key=lambda x: (x.get("index") or 0, x.get("episode_id") or 0)):
            episode_id = item.get("episode_id")
            if episode_id is None:
                continue
            published = _parse_start_time(item.get("start_time"))
            if published is None:
                # Глава без даты выхода считается ещё не опубликованной:
                # не создаём «призрачные» записи из анонсов.
                continue
            label = normalize_chapter_label(str(item.get("episode_name") or "")) or f"Эпизод {episode_id}"
            if published > today:
                future_dates.append(published)
                continue

            number = parse_chapter_number(label)
            kind = "regular" if number is not None else "special"
            access = _episode_access(item)
            releases.append(
                ReleaseInfo(
                    external_id=str(episode_id),
                    number=number,
                    label=label,
                    title=None,
                    url=f"https://pocket.shonenmagazine.com/title/{title_id}/episode/{episode_id}"
                    if title_id
                    else str(item.get("url") or ""),
                    published_at=published,
                    access_status=access,
                    kind=kind,
                )
            )

        if not releases:
            raise SourceError("На Magazine Pocket не найдено ни одной вышедшей главы")
        resolve_release_numbers(releases)

        fallback_title = clean_space(page_title.split(" | ")[0]) or None
        title_original = clean_space(nuxt.get("title_name")) or fallback_title
        next_text = clean_space(nuxt.get("next_updated_text"))
        next_date = infer_upcoming_month_day(next_text)
        if next_date is None and future_dates:
            next_date = min(future_dates)

        return CheckResult(
            releases=releases,
            metadata=SourceMetadata(
                title_original=title_original,
                cover_url=nuxt.get("thumbnail_rect_image_url"),
                description=clean_space(nuxt.get("introduction_text") or meta_description)[:2000] or None,
                next_release_date=next_date,
                next_release_announcement=next_text or f"Анонс: {next_date.strftime('%d.%m.%Y')}" if next_date else None,
                update_schedule=clean_space(nuxt.get("new_episode_update_cycle_text")) or None,
            ),
        )

    @staticmethod
    def _collect_items(responses: list[Any], title_id: str = "") -> list[dict[str, Any]]:
        collected: dict[int, dict[str, Any]] = {}
        expected_title_id: int | None = None
        if title_id.isdigit():
            expected_title_id = int(title_id)
        for response in responses:
            try:
                payload = response.json()
            except Exception:
                continue
            for item in payload.get("episode_list") or []:
                if not isinstance(item, dict) or item.get("episode_id") is None:
                    continue
                # Pocket иногда подмешивает в ответ эпизоды другого тайтла
                # (например, только что вышедшую главу соседней серии).
                item_title_id = item.get("title_id")
                if expected_title_id is not None and item_title_id is not None:
                    try:
                        if int(item_title_id) != expected_title_id:
                            continue
                    except (TypeError, ValueError):
                        continue
                collected[int(item["episode_id"])] = item
        return list(collected.values())
