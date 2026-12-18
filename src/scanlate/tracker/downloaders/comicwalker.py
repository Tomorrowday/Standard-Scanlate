from __future__ import annotations

import time
from pathlib import Path

from ..errors import LockedContentError
from ..sources.http import make_client
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page, xor_bytes

VIEWER_API = "https://comic-walker.com/api/contents/viewer"
IMAGE_SIZE = "width:1284"


class ComicWalkerDownloader(BaseDownloader):
    name = "comicwalker-http"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        episode_id = request.external_id
        if not episode_id:
            raise DownloadError("Не удалось определить ID главы ComicWalker")
        referer = "https://comic-walker.com/"
        with make_client(referer=referer) as client:
            response = client.get(
                VIEWER_API,
                params={"episodeId": episode_id, "imageSizeType": IMAGE_SIZE},
                headers={"Accept": "application/json"},
            )
            if response.status_code in (401, 403):
                raise LockedContentError("Глава ComicWalker недоступна без входа/покупки")
            if response.status_code == 404:
                raise DownloadError("ComicWalker не нашёл главу (возможно, она удалена)")
            if response.status_code != 200:
                raise DownloadError(f"ComicWalker viewer API вернул HTTP {response.status_code}")
            try:
                payload = response.json()
            except ValueError as exc:
                raise DownloadError("ComicWalker viewer API вернул не JSON") from exc

            manuscripts = payload.get("manuscripts")
            if not isinstance(manuscripts, list) or not manuscripts:
                raise LockedContentError("ComicWalker не вернул страницы главы (закрыта или требует входа)")
            ordered = sorted(
                (m for m in manuscripts if isinstance(m, dict) and m.get("drmImageUrl")),
                key=lambda m: m.get("page") if isinstance(m.get("page"), int) else 0,
            )
            if not ordered:
                raise LockedContentError("В ответе ComicWalker нет изображений страниц")

            total = len(ordered)
            progress(2, f"Найдено страниц: {total}")
            for index, manuscript in enumerate(ordered, start=1):
                data: bytes | None = None
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        image_response = client.get(str(manuscript["drmImageUrl"]))
                        if image_response.status_code in (401, 403):
                            raise LockedContentError("Изображение главы ComicWalker недоступно")
                        if image_response.status_code != 200 or not image_response.content:
                            raise DownloadError(f"HTTP {image_response.status_code} на странице {index}")
                        data = image_response.content
                        mode = str(manuscript.get("drmMode") or "").lower()
                        drm_hash = str(manuscript.get("drmHash") or "").split("_")[0]
                        if drm_hash and (mode == "xor" or not mode):
                            data = xor_bytes(data, bytes.fromhex(drm_hash[:16]))
                        if not data.startswith((b"\xff\xd8\xff", b"\x89PNG", b"RIFF")):
                            raise DownloadError("Получен не графический файл (возможно, изменилась защита страниц)")
                        break
                    except LockedContentError:
                        raise
                    except Exception as exc:  # noqa: BLE001
                        last_error = exc
                        time.sleep(0.5 * (attempt + 1))
                if data is None:
                    raise DownloadError(f"Не удалось скачать страницу {index}: {last_error}")

                save_page(target_dir, index, data)
                progress(5 + (index / total) * 90, f"Скачано страниц: {index}/{total}")
                if index < total:
                    time.sleep(0.15)

        return DownloadOutcome(pages=total, adapter=self.name)
