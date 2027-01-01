from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from ..errors import LockedContentError
from ..sources.browser import goto_with_retry
from ..sources.http import make_client
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page, unscramble_pocket_image


class PocketDownloader(BaseDownloader):
    name = "pocket-browser"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        chapter_url = request.chapter_url
        if not chapter_url and request.external_id:
            chapter_url = request.series_url.rstrip("/") + f"/episode/{request.external_id}"
        if not chapter_url:
            raise DownloadError("Не удалось определить ссылку на главу Magazine Pocket")

        viewer_responses: list[Any] = []
        page_text = ""
        with request.context.browser() as browser:
            page = browser.pages[0] if browser.pages else browser.new_page()

            def on_response(response: Any) -> None:
                if "se-api.pocket.shonenmagazine.com/web/episode/viewer" in response.url:
                    viewer_responses.append(response)

            page.on("response", on_response)
            progress(2, "Открываем главу на Magazine Pocket…")
            try:
                goto_with_retry(page, chapter_url)
            except Exception as exc:  # noqa: BLE001
                raise DownloadError(f"Не удалось открыть главу Magazine Pocket: {exc}") from exc
            for _ in range(30):
                page.wait_for_timeout(1000)
                if viewer_responses:
                    break
                # Если появилось уведомление о покупке, ждать API бессмысленно.
                try:
                    text_now = page.locator("body").inner_text(timeout=1000)
                except Exception:
                    text_now = ""
                if any(marker in text_now for marker in ("購入", "ポイントが不足", "チケットが不足")) and "ページ" not in text_now:
                    page_text = text_now
                    break

            payload: dict[str, Any] | None = None
            if viewer_responses:
                response = viewer_responses[0]
                try:
                    raw = response.json()
                    if isinstance(raw, dict):
                        payload = raw
                except Exception as exc:  # noqa: BLE001
                    raise DownloadError(f"Не удалось прочитать ответ Magazine Pocket: {exc}") from exc
            if payload is None:
                try:
                    page_text = page.locator("body").inner_text(timeout=2000)
                except Exception:
                    page_text = ""
                if any(marker in page_text for marker in ("購入", "ポイント", "チケット", "ログイン")):
                    raise LockedContentError(
                        "Глава Magazine Pocket недоступна для чтения в текущей сессии (нужен вход, билет или покупка)"
                    )
                raise DownloadError("Magazine Pocket не вернул страницы главы (возможно, изменился API)")

            if payload.get("status") != "success" or not payload.get("page_list"):
                message = str(payload.get("error_message") or "").strip()
                raise LockedContentError(
                    "Глава Magazine Pocket закрыта или недоступна в текущей сессии"
                    + (f": {message}" if message else "")
                )

            urls = [str(url) for url in payload["page_list"] if url]
            if not urls:
                raise LockedContentError("Magazine Pocket вернул пустой список страниц")

            scramble_seed = str(payload.get("scramble_seed") or "")
            try:
                title_id = int(payload.get("title_id") or 0)
                episode_id = int(payload.get("episode_id") or 0)
            except (TypeError, ValueError):
                title_id = 0
                episode_id = 0
            if not title_id or not episode_id:
                match = re.search(r"/title/(\d+)(?:/episode/(\d+))?", chapter_url)
                if match:
                    title_id = title_id or int(match.group(1))
                    episode_id = episode_id or int(match.group(2) or 0)

            def decode_page(data: bytes) -> bytes:
                if not scramble_seed:
                    return data
                return unscramble_pocket_image(data, scramble_seed, title_id, episode_id)

            total = len(urls)
            progress(5, f"Найдено страниц: {total}")
            with make_client(referer=chapter_url) as client:
                for index, url in enumerate(urls, start=1):
                    data: bytes | None = None
                    last_error: Exception | None = None
                    for attempt in range(2):
                        try:
                            response = client.get(url)
                            if response.status_code != 200 or not response.content:
                                raise DownloadError(f"HTTP {response.status_code} на странице {index}")
                            data = decode_page(response.content)
                            save_page(target_dir, index, data)
                            break
                        except Exception as exc:  # noqa: BLE001
                            last_error = exc
                            time.sleep(0.4 * (attempt + 1))
                    if data is None:
                        # Запасной путь: скачать через сессию браузера (куки профиля).
                        try:
                            api_response = browser.request.get(url, headers={"Referer": chapter_url})
                            if api_response.status == 200:
                                data = decode_page(api_response.body())
                                save_page(target_dir, index, data)
                            else:
                                last_error = DownloadError(f"HTTP {api_response.status}")
                        except Exception as exc:  # noqa: BLE001
                            last_error = exc
                    if data is None:
                        raise DownloadError(f"Не удалось скачать страницу {index}: {last_error}")
                    progress(5 + (index / total) * 90, f"Скачано страниц: {index}/{total}")
                    if index < total:
                        time.sleep(0.12)

        return DownloadOutcome(pages=total, adapter=self.name)
