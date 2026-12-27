from __future__ import annotations

import time
from pathlib import Path

from ..errors import LockedContentError
from ..sources.sixb import (
    BASE_URL,
    SixBApiError,
    SixBClient,
    build_image_url,
    manifest_page_files,
    parse_source_ref,
    pick_edition,
    pick_image_format,
    problem_code,
    problem_text,
)
from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest, ProgressCallback
from .utils import save_page

LOCKED_MESSAGE = "Глава 6B недоступна для чтения (закрыта, нужна аренда за монеты или вход)"


class SixBDownloader(BaseDownloader):
    name = "6b-http"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        chapter_id = request.external_id
        if not chapter_id and request.chapter_url:
            _work_id, parsed_chapter = parse_source_ref(request.chapter_url)
            chapter_id = parsed_chapter
        if not chapter_id:
            raise DownloadError("Не удалось определить ID главы 6B")
        chapter_url = request.chapter_url or f"{BASE_URL}/read/{chapter_id}"

        progress(2, "Открываем главу 6B…")
        try:
            with SixBClient(request.context.config) as client:
                session_response = client.post(
                    f"/chapters/{chapter_id}/reading-sessions",
                    body={"purpose": "open"},
                )
                if session_response.status_code == 404:
                    raise DownloadError("Глава 6B не найдена")
                if session_response.status_code in (401, 402, 403) or problem_code(session_response) == "rental_required":
                    raise LockedContentError(LOCKED_MESSAGE)
                if session_response.status_code not in (200, 201):
                    raise DownloadError(
                        problem_text(
                            session_response,
                            f"6B вернул HTTP {session_response.status_code} при открытии главы",
                        )
                    )
                try:
                    session_data = session_response.json()
                except ValueError as exc:
                    raise DownloadError("6B вернул не JSON при открытии главы") from exc
                if not isinstance(session_data, dict):
                    raise DownloadError("6B вернул некорректные данные главы")

                session_id = str(session_data.get("id") or "")
                images = session_data.get("images")
                manifest = session_data.get("manifest")
                if not isinstance(images, dict) or not images.get("base_url"):
                    raise DownloadError("6B не вернул параметры изображений главы")
                if not isinstance(manifest, dict):
                    raise DownloadError("6B не вернул список страниц главы")
                pages = manifest_page_files(manifest)
                if not pages:
                    raise LockedContentError(LOCKED_MESSAGE)

                edition = pick_edition(images)
                image_format = pick_image_format(images)
                total = len(pages)
                progress(5, f"Найдено страниц: {total}")

                for index, file_key in enumerate(pages, start=1):
                    data: bytes | None = None
                    last_error: Exception | None = None
                    reissued = False
                    attempt = 0
                    while attempt < 3:
                        attempt += 1
                        url = build_image_url(images, edition, image_format, file_key)
                        try:
                            image_response = client.fetch(url, headers={"Referer": chapter_url})
                        except SixBApiError as exc:
                            last_error = exc
                            time.sleep(0.4 * attempt)
                            continue

                        if image_response.status_code in (403, 410) and session_id and not reissued:
                            reissue = client.post(
                                f"/chapters/{chapter_id}/reading-sessions",
                                body={"purpose": "reissue", "parent_session_id": session_id},
                            )
                            if reissue.status_code in (200, 201):
                                try:
                                    reissue_data = reissue.json()
                                except ValueError:
                                    reissue_data = None
                                if isinstance(reissue_data, dict):
                                    new_images = reissue_data.get("images")
                                    if isinstance(new_images, dict) and new_images.get("base_url"):
                                        images = new_images
                                        edition = pick_edition(images)
                                        image_format = pick_image_format(images)
                                    session_id = str(reissue_data.get("id") or session_id)
                                    reissued = True
                                    attempt -= 1
                                    continue
                            if reissue.status_code in (401, 402, 403) or problem_code(reissue) == "rental_required":
                                raise LockedContentError(LOCKED_MESSAGE)

                        if image_response.status_code in (401, 402, 403, 410):
                            raise LockedContentError("Изображение главы 6B недоступно для чтения")
                        if image_response.status_code != 200 or not image_response.content:
                            last_error = DownloadError(
                                f"HTTP {image_response.status_code} на странице {index}"
                            )
                            time.sleep(0.4 * attempt)
                            continue
                        try:
                            save_page(target_dir, index, image_response.content)
                            data = image_response.content
                            break
                        except Exception as exc:  # noqa: BLE001
                            last_error = exc
                            time.sleep(0.4 * attempt)

                    if data is None:
                        raise DownloadError(f"Не удалось скачать страницу {index}: {last_error}")
                    progress(5 + (index / total) * 90, f"Скачано страниц: {index}/{total}")
                    if index < total:
                        time.sleep(0.05)
        except SixBApiError as exc:
            raise DownloadError(str(exc)) from exc

        return DownloadOutcome(pages=len(pages), adapter=self.name)
