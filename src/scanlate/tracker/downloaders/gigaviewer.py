from __future__ import annotations

import time
from pathlib import Path

from ..errors import LockedContentError
from ..sources.browser import goto_with_retry
from ..sources.gigaviewer import parse_episode_page, site_origin
from ..sources.http import make_client
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page, unscramble_baku_image


class GigaViewerDownloader(BaseDownloader):
    name = "gigaviewer-browser"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        chapter_url = request.chapter_url
        if not chapter_url and request.external_id:
            chapter_url = f"{site_origin(request.series_url)}/episode/{request.external_id}"
        if not chapter_url:
            raise DownloadError("Не удалось определить ссылку на главу")
        origin = site_origin(chapter_url)

        progress(2, "Открываем главу…")
        # Страница открывается в постоянном профиле браузера: так запрос уходит
        # с cookies сессии (вход, билеты, бесплатный период на площадке).
        with request.context.browser(viewport={"width": 1280, "height": 900}) as browser:
            page = browser.pages[0] if browser.pages else browser.new_page()
            page.set_default_timeout(20_000)
            try:
                response = goto_with_retry(page, chapter_url)
            except Exception as exc:  # noqa: BLE001
                raise DownloadError(f"Не удалось открыть главу на сайте: {exc}") from exc
            if response is not None:
                if response.status == 403:
                    raise DownloadError(
                        "Сайт вернул HTTP 403 (доступ ограничен, возможно, только с японского IP)"
                    )
                if response.status == 404:
                    raise DownloadError("Глава не найдена на сайте (возможно, удалена)")
                if response.status != 200:
                    raise DownloadError(f"Сайт вернул HTTP {response.status}")
                try:
                    html_text = response.text()
                except Exception:  # noqa: BLE001
                    html_text = page.content()
            else:
                html_text = page.content()
            cookies = browser.cookies()

        _payload, readable, _soup = parse_episode_page(html_text)
        if not readable:
            raise DownloadError("На странице главы не найден блок с данными ридера")

        structure = readable.get("pageStructure")
        raw_pages = structure.get("pages") if isinstance(structure, dict) else None
        scramble_mode = str(structure.get("choJuGiga") or "") if isinstance(structure, dict) else ""
        urls: list[str] = []
        if isinstance(raw_pages, list):
            for page in raw_pages:
                if not isinstance(page, dict):
                    continue
                src = page.get("src")
                page_type = str(page.get("type") or "main")
                if (
                    isinstance(src, str)
                    and src.startswith(("http://", "https://"))
                    and page_type not in ("link", "other", "backMatter", "back_matter", "ad")
                ):
                    urls.append(src)
        if not urls:
            raise LockedContentError(
                "Глава недоступна для чтения в текущей сессии (закрыта, истёк срок или требуется вход/покупка)"
            )

        with make_client(referer=origin + "/") as client:
            for cookie in cookies:
                name = cookie.get("name")
                value = cookie.get("value")
                if not name or value is None:
                    continue
                client.cookies.set(
                    str(name),
                    str(value),
                    domain=str(cookie.get("domain") or ""),
                    path=str(cookie.get("path") or "/"),
                )

            total = len(urls)
            progress(5, f"Найдено страниц: {total}")
            for index, url in enumerate(urls, start=1):
                data: bytes | None = None
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        image_response = client.get(url, headers={"Referer": chapter_url})
                        if image_response.status_code in (401, 403):
                            raise LockedContentError("Изображение главы недоступно")
                        if image_response.status_code != 200 or not image_response.content:
                            raise DownloadError(f"HTTP {image_response.status_code} на странице {index}")
                        data = image_response.content
                        if scramble_mode == "baku":
                            data = unscramble_baku_image(data)
                        save_page(target_dir, index, data)
                        break
                    except LockedContentError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        time.sleep(0.4 * (attempt + 1))
                if data is None:
                    raise DownloadError(f"Не удалось скачать страницу {index}: {last_error}")
                progress(5 + (index / total) * 90, f"Скачано страниц: {index}/{total}")
                if index < total:
                    time.sleep(0.1)

        return DownloadOutcome(pages=total, adapter=self.name)
