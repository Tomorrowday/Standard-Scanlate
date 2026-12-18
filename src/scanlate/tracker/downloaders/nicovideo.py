from __future__ import annotations

import re
import time
from pathlib import Path
from urllib.parse import urlsplit

from ..errors import LockedContentError
from ..sources.http import make_client
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page, xor_bytes

FRAMES_API = "https://api.nicomanga.jp/api/v1/app/manga/episodes/{episode_id}/frames"


class NicoVideoDownloader(BaseDownloader):
    name = "nicovideo-http"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        episode_id = request.external_id
        if not episode_id and request.chapter_url:
            match = re.search(r"/watch/(?:mg)?(\d+)", request.chapter_url)
            episode_id = match.group(1) if match else None
        if not episode_id:
            raise DownloadError("Не удалось определить ID главы NicoNico")

        referer = "https://sp.manga.nicovideo.jp/"
        with make_client(referer=referer) as client:
            frames = self._fetch_frames(client, episode_id, referer)
            if not frames:
                raise LockedContentError("NicoNico не вернул страницы главы: возможно, глава закрыта или требует покупки")

            total = len(frames)
            progress(2, f"Найдено страниц: {total}")
            for index, frame in enumerate(frames, start=1):
                url = frame["url"]
                key = frame["key"]
                data: bytes | None = None
                last_error: Exception | None = None
                for attempt in range(3):
                    try:
                        response = client.get(url, headers={"Referer": referer})
                        if response.status_code in (401, 403):
                            raise LockedContentError("Изображение главы NicoNico недоступно без входа/покупки")
                        if response.status_code != 200 or not response.content:
                            raise DownloadError(f"HTTP {response.status_code} на странице {index}")
                        data = xor_bytes(response.content, key)
                        if not data.startswith((b"\xff\xd8\xff", b"\x89PNG", b"RIFF")):
                            raise DownloadError("После расшифровки получен не графический файл")
                        break
                    except LockedContentError:
                        raise
                    except Exception as exc:  # noqa: BLE001 - повторяем сетевые сбои
                        last_error = exc
                        time.sleep(0.6 * (attempt + 1))
                if data is None:
                    raise DownloadError(f"Не удалось скачать страницу {index}: {last_error}")

                save_page(target_dir, index, data)
                progress(5 + (index / total) * 90, f"Скачано страниц: {index}/{total}")
                if index < total:
                    time.sleep(0.2)

        return DownloadOutcome(pages=total, adapter=self.name)

    @staticmethod
    def _fetch_frames(client, episode_id: str, referer: str) -> list[dict[str, object]]:
        response = client.get(FRAMES_API.format(episode_id=episode_id), headers={"Referer": referer})
        if response.status_code in (401, 403, 404):
            raise LockedContentError("Страницы главы NicoNico недоступны (закрыта или требует входа)")
        if response.status_code != 200:
            raise DownloadError(f"NicoNico frames API вернул HTTP {response.status_code}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise DownloadError("NicoNico frames API вернул не JSON") from exc
        result = (payload.get("data") or {}).get("result")
        if isinstance(result, dict):
            items = result.get("frames") or []
        elif isinstance(result, list):
            items = result
        else:
            items = []

        frames: list[dict[str, object]] = []
        seen: set[str] = set()
        for item in items:
            if not isinstance(item, dict):
                continue
            meta = item.get("meta") or item.get("frame") or item
            if not meta.get("source_url"):
                continue
            url = str(meta["source_url"])
            if url in seen:
                continue
            seen.add(url)
            key_hex = ""
            raw_hash = str(meta.get("drm_hash") or "")
            segment = ""
            try:
                parts = urlsplit(url).path.split("/")
                if "image" in parts:
                    segment = parts[parts.index("image") + 1]
            except ValueError:
                segment = ""
            for candidate in (raw_hash, segment):
                token = candidate.split("_")[0]
                if re.fullmatch(r"[0-9a-fA-F]{16,}", token):
                    key_hex = token[:16]
                    break
            key = bytes.fromhex(key_hex) if key_hex else b""
            frames.append({"url": url, "key": key})
        return frames
