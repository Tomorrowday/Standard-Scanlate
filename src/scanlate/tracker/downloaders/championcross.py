from __future__ import annotations

import html as html_lib
import re
import time
from pathlib import Path
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..errors import LockedContentError
from ..sources.championcross import BASE_URL, GEO_BLOCK_MESSAGE
from ..sources.http import make_client
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page

_IMAGE_RE = re.compile(
    r"https?://[^\s\"'<>\\]+?\.(?:jpe?g|png|webp|avif)(?:\?[^\s\"'<>\\]*)?", re.IGNORECASE
)


def _looks_like_page_image(url: str) -> bool:
    lower = url.lower()
    if any(token in lower for token in ("-sm.webp", "-th.webp", "/series/", "/articlevisual/", "/content/", "/images/", "/icons/", "favicon", ".svg")):
        return False
    return any(token in lower for token in ("/episode/", "/page/", "/pages/", "/viewer/", "/book/", "/content-page/"))


class ChampionCrossDownloader(BaseDownloader):
    name = "championcross-http"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        chapter_url = request.chapter_url
        if not chapter_url and request.external_id:
            chapter_url = f"{BASE_URL}/episodes/{request.external_id}"
        if not chapter_url:
            raise DownloadError("Не удалось определить ссылку на главу Champion Cross")

        with make_client(referer=BASE_URL + "/") as client:
            response = client.get(chapter_url)
            if response.status_code == 403:
                raise DownloadError(GEO_BLOCK_MESSAGE)
            if response.status_code == 404:
                raise DownloadError("Глава Champion Cross не найдена")
            if response.status_code != 200:
                raise DownloadError(f"Champion Cross вернул HTTP {response.status_code}")

            progress(2, "Ищем страницы главы…")
            page_html = response.text
            soup = BeautifulSoup(page_html, "html.parser")
            if any(
                marker in soup.get_text(" ", strip=True)[:4000]
                for marker in ("この話は読めません", "購入が必要", "ログインが必要")
            ):
                raise LockedContentError("Глава Champion Cross недоступна для чтения в текущей сессии")

            candidates: list[str] = []
            seen: set[str] = set()

            def add(url: str) -> None:
                absolute = urljoin(chapter_url, url)
                if _looks_like_page_image(absolute) and absolute not in seen:
                    seen.add(absolute)
                    candidates.append(absolute)

            # Страницы могут лежать как в HTML-разметке, так и в RSC/flight-данных Next.js.
            for img in soup.select("img[src], img[data-src]"):
                add(str(img.get("src") or img.get("data-src") or ""))
            for match in _IMAGE_RE.finditer(html_lib.unescape(page_html)):
                add(match.group(0))

            if not candidates:
                # Запасной поиск по массивам "pages"/"images" в JSON.
                for array_match in re.finditer(r'"(?:pages|pageImages|images|contents)"\s*:\s*\[(.*?)\]', page_html, re.S):
                    for match in _IMAGE_RE.finditer(html_lib.unescape(array_match.group(1))):
                        add(match.group(0))

            if not candidates:
                raise DownloadError(
                    "Champion Cross: не удалось найти страницы главы (глава закрыта или сайт изменил формат)"
                )

            total = len(candidates)
            progress(5, f"Найдено страниц: {total}")
            for index, url in enumerate(candidates, start=1):
                data: bytes | None = None
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        image_response = client.get(url, headers={"Referer": chapter_url})
                        if image_response.status_code in (401, 403):
                            raise LockedContentError("Изображение главы Champion Cross недоступно")
                        if image_response.status_code != 200 or not image_response.content:
                            raise DownloadError(f"HTTP {image_response.status_code} на странице {index}")
                        data = image_response.content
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
