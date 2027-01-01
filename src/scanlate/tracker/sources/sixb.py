from __future__ import annotations

import json
import os
import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..parsing import (
    clean_space,
    jst_today,
    normalize_chapter_label,
    parse_chapter_number,
    parse_iso_to_jst_date,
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

BASE_URL = "https://6b-manga.com"
API_BASE_URL = f"{BASE_URL}/api/v1"
SIXB_APP_VERSION = "202612251519"
SESSION_COOKIE = "__Host-6b_session"
SESSION_FILE = "6b_session.json"

_SOURCE_REF_RE = re.compile(r"/(w|read)/([0-9A-HJKMNP-TV-Za-z]{26})(?:/|$)")
_WEEKDAYS = {
    "mon": "月",
    "tue": "火",
    "wed": "水",
    "thu": "木",
    "fri": "金",
    "sat": "土",
    "sun": "日",
}


class SixBApiError(Exception):
    """Не удалось создать гостевую сессию 6B или выполнить запрос к API."""

    def __init__(self, message: str, *, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


def problem_code(response: httpx.Response) -> str | None:
    try:
        payload = response.json()
    except ValueError:
        return None
    if isinstance(payload, dict):
        code = payload.get("code")
        if isinstance(code, str):
            return code
    return None


def problem_text(response: httpx.Response, fallback: str) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict):
        for key in ("detail", "message", "title"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return fallback


def parse_source_ref(url: str) -> tuple[str | None, str | None]:
    """Возвращает (work_id, chapter_id) из ссылки /w/<id> или /read/<id>."""
    match = _SOURCE_REF_RE.search(urlsplit(url).path)
    if not match:
        return None, None
    kind, value = match.groups()
    if kind == "w":
        return value, None
    return None, value


def build_image_url(images: dict[str, Any], edition: str, image_format: str, file_key: str) -> str:
    template = str(
        images.get("url_template")
        or "{base_url}{edition}/{format}/{file}.{format}?{signature_query}"
    )
    editions = images.get("editions") if isinstance(images.get("editions"), dict) else {}
    edition_info = editions.get(edition) if isinstance(editions.get(edition), dict) else {}
    edition_path = str(edition_info.get("path") or edition)
    return (
        template.replace("{base_url}", str(images.get("base_url") or ""))
        .replace("{edition}", edition_path)
        .replace("{format}", image_format)
        .replace("{file}", file_key)
        .replace("{signature_query}", str(images.get("signature_query") or ""))
    )


def pick_edition(images: dict[str, Any]) -> str:
    editions = images.get("editions") if isinstance(images.get("editions"), dict) else {}
    for name in ("zoom", "everyday"):
        info = editions.get(name)
        if isinstance(info, dict) and str(info.get("path") or "").strip():
            return name
    return "everyday"


def pick_image_format(images: dict[str, Any]) -> str:
    formats = images.get("formats")
    if isinstance(formats, list):
        for candidate in ("webp", "avif", "jpg", "jpeg", "png"):
            if candidate in formats:
                return candidate
    return "webp"


def manifest_page_files(manifest: dict[str, Any]) -> list[str]:
    raw_pages = manifest.get("pages")
    if not isinstance(raw_pages, list):
        return []
    result: list[str] = []
    for page in raw_pages:
        if not isinstance(page, dict) or page.get("kind") == "ad_slot":
            continue
        files = page.get("files")
        if not isinstance(files, dict):
            continue
        file_key = str(files.get("whole") or "").strip()
        if file_key:
            result.append(file_key)
    return result


class SixBClient:
    """HTTP-клиент 6B с постоянной гостевой сессией (provisional user)."""

    def __init__(
        self,
        config: Any | None = None,
        *,
        data_dir: str | Path | None = None,
        referer: str | None = None,
    ):
        if data_dir is None and config is not None:
            candidate = getattr(config, "data_dir", None)
            if candidate is not None:
                data_dir = candidate
        self.data_dir = Path(data_dir) if data_dir is not None else None
        self._client = make_client(referer=referer or BASE_URL + "/", timeout=30.0)
        self._client.headers.update(
            {
                "Accept": "application/json",
                "X-Client-Platform": "web",
                "X-App-Version": SIXB_APP_VERSION,
                "Origin": BASE_URL,
            }
        )
        self._loaded = False
        self._install_id: str | None = None

    def __enter__(self) -> "SixBClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        try:
            self._client.close()
        except Exception:  # noqa: BLE001
            pass

    @property
    def _session_path(self) -> Path | None:
        return self.data_dir / SESSION_FILE if self.data_dir is not None else None

    def _load_session(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        path = self._session_path
        if path is None or not path.exists():
            return
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(payload, dict):
            return
        cookie = payload.get("cookie")
        if isinstance(cookie, str) and cookie:
            self._client.cookies.set(SESSION_COOKIE, cookie, domain="6b-manga.com", path="/")
        install_id = payload.get("install_id")
        if isinstance(install_id, str) and install_id:
            self._install_id = install_id

    def _save_session(self, cookie: str, install_id: str) -> None:
        self._install_id = install_id
        path = self._session_path
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
            tmp.write_text(
                json.dumps({"cookie": cookie, "install_id": install_id}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, path)
        except OSError:
            pass

    def _create_session(self) -> None:
        install_id = self._install_id or str(uuid.uuid4())
        for _attempt in range(3):
            body = {
                "install_id": install_id,
                "platform": "web",
                "app_version": SIXB_APP_VERSION,
                "client_build": None,
                "os_version": None,
                "model": None,
                "entry_source": None,
            }
            try:
                response = self._client.post(
                    f"{API_BASE_URL}/provisional-users",
                    json=body,
                    headers={"Idempotency-Key": str(uuid.uuid4())},
                )
            except httpx.HTTPError as exc:
                raise SixBApiError(f"Не удалось подключиться к 6B: {exc}") from exc
            if response.status_code in (200, 201):
                cookie = self._client.cookies.get(SESSION_COOKIE)
                if cookie:
                    self._save_session(cookie, install_id)
                    return
                raise SixBApiError("6B не выдал гостевую сессию")
            code = problem_code(response)
            if code == "already_authenticated":
                cookie = self._client.cookies.get(SESSION_COOKIE)
                if cookie:
                    self._save_session(cookie, install_id)
                    return
            if code == "provisional_user_already_created":
                install_id = str(uuid.uuid4())
                continue
            raise SixBApiError(
                problem_text(response, f"6B не смог создать гостевую сессию (HTTP {response.status_code})"),
                status=response.status_code,
                code=code,
            )
        raise SixBApiError("6B не смог создать гостевую сессию")

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: Any | None = None,
        headers: dict[str, str] | None = None,
        retry_auth: bool = True,
    ) -> httpx.Response:
        self._load_session()
        if not self._client.cookies.get(SESSION_COOKIE):
            self._create_session()
        try:
            response = self._client.request(
                method,
                f"{API_BASE_URL}{path}",
                params=params,
                json=body,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise SixBApiError(f"Не удалось подключиться к 6B: {exc}") from exc
        if retry_auth and response.status_code == 401 and problem_code(response) == "unauthenticated":
            self._client.cookies.clear()
            path_to_session = self._session_path
            if path_to_session is not None:
                try:
                    path_to_session.unlink(missing_ok=True)
                except OSError:
                    pass
            self._install_id = None
            self._create_session()
            try:
                response = self._client.request(
                    method,
                    f"{API_BASE_URL}{path}",
                    params=params,
                    json=body,
                    headers=headers,
                )
            except httpx.HTTPError as exc:
                raise SixBApiError(f"Не удалось подключиться к 6B: {exc}") from exc
        return response

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> httpx.Response:
        return self._request("GET", path, params=params)

    def post(
        self,
        path: str,
        *,
        body: Any | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        return self._request("POST", path, body=body, headers=headers)

    def fetch(self, url: str, *, headers: dict[str, str] | None = None) -> httpx.Response:
        request_headers = {"Accept": "*/*"}
        if headers:
            request_headers.update(headers)
        try:
            return self._client.get(url, headers=request_headers)
        except httpx.HTTPError as exc:
            raise SixBApiError(f"Не удалось скачать файл с 6B: {exc}") from exc


def _access_status(access: Any) -> str:
    state = ""
    if isinstance(access, dict):
        state = str(access.get("state") or access.get("kind") or "").strip()
    if state in ("always_free", "first_read_free", "renting", "reward_ad", "admin"):
        return "free"
    if state == "rental_expired":
        return "expired"
    if state in ("rental_required", "coin_rental"):
        return "locked"
    return "unknown"


def _cover_url(work: dict[str, Any]) -> str | None:
    for key in ("key_visual", "portrait", "thumbnail", "banner"):
        image = work.get(key)
        if not isinstance(image, dict):
            continue
        urls = image.get("urls")
        if isinstance(urls, dict):
            for image_format in ("webp", "avif"):
                value = urls.get(image_format)
                if isinstance(value, str) and value:
                    return value
            for value in urls.values():
                if isinstance(value, str) and value:
                    return value
        direct = image.get("url")
        if isinstance(direct, str) and direct:
            return direct
        variants = image.get("variants")
        if isinstance(variants, list):
            for variant in reversed(variants):
                if isinstance(variant, dict):
                    value = variant.get("url")
                    if isinstance(value, str) and value:
                        return value
    return None


def _schedule_text(work: dict[str, Any]) -> str | None:
    interval = str(work.get("publish_interval") or "").strip()
    weekday = _WEEKDAYS.get(str(work.get("publish_weekday") or "").strip().lower())
    if weekday:
        if interval == "weekly":
            return f"毎週{weekday}曜更新"
        if interval == "biweekly":
            return f"隔週{weekday}曜更新"
        if interval == "monthly":
            return f"毎月{weekday}曜更新"
        return f"{weekday}曜更新"
    if interval == "irregular":
        return "不定期更新"
    return None


def _fetch_chapters(client: SixBClient, work_id: str, site_name: str = "6B") -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    cursor: str | None = None
    for _page in range(100):
        params: dict[str, Any] = {"order": "asc", "limit": 100}
        if cursor:
            params["cursor"] = cursor
        response = client.get(f"/works/{work_id}/chapters", params=params)
        if response.status_code != 200:
            raise SourceError(
                problem_text(response, f"{site_name} вернул HTTP {response.status_code} при загрузке списка глав")
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise SourceError(f"{site_name}: API списка глав вернул не JSON") from exc
        if not isinstance(payload, dict):
            break
        page_items = payload.get("data")
        if not isinstance(page_items, list):
            break
        added = 0
        for item in page_items:
            if not isinstance(item, dict):
                continue
            item_id = str(item.get("id") or "")
            if not item_id or item_id in seen:
                continue
            seen.add(item_id)
            items.append(item)
            added += 1
        next_cursor = payload.get("next_cursor")
        if not next_cursor or added == 0:
            break
        cursor = str(next_cursor)
    return items


class SixBAdapter:
    """6B Manga: JSON API ридера, гостевая сессия создаётся автоматически."""

    def check(self, source_url: str, context: AdapterContext) -> CheckResult:
        work_id, chapter_id = parse_source_ref(source_url)
        if not work_id and not chapter_id:
            raise SourceError(
                "Укажите ссылку на тайтл 6B вида /w/<id> или на главу вида /read/<id>"
            )

        try:
            with SixBClient(context.config) as client:
                if not work_id:
                    assert chapter_id is not None
                    response = client.post(
                        f"/chapters/{chapter_id}/reading-sessions",
                        body={"purpose": "open"},
                    )
                    if response.status_code not in (200, 201):
                        try:
                            payload = response.json()
                        except ValueError:
                            payload = None
                        if isinstance(payload, dict):
                            context_data = payload.get("chapter_context")
                            if isinstance(context_data, dict):
                                work_id = str(context_data.get("work_id") or "") or None
                        if not work_id:
                            code = problem_code(response)
                            if response.status_code == 404:
                                raise SourceError("Глава 6B не найдена")
                            if code == "rental_required":
                                raise SourceError(
                                    "Глава 6B доступна только за монеты; укажите ссылку на тайтл /w/<id>"
                                )
                            raise SourceError(
                                problem_text(
                                    response,
                                    f"6B вернул HTTP {response.status_code} при открытии главы",
                                )
                            )
                    else:
                        try:
                            payload = response.json()
                        except ValueError as exc:
                            raise SourceError("6B вернул не JSON при открытии главы") from exc
                        work_id = str(((payload.get("work") or {}).get("id") if isinstance(payload, dict) else "") or "")
                        if not work_id:
                            raise SourceError("6B не вернул ID тайтла для этой главы")

                work_response = client.get(f"/works/{work_id}")
                if work_response.status_code != 200:
                    if work_response.status_code == 404:
                        raise SourceError("Тайтл 6B не найден")
                    raise SourceError(
                        problem_text(
                            work_response,
                            f"6B вернул HTTP {work_response.status_code} при загрузке тайтла",
                        )
                    )
                try:
                    work = work_response.json()
                except ValueError as exc:
                    raise SourceError("6B вернул не JSON при загрузке тайтла") from exc
                if not isinstance(work, dict):
                    raise SourceError("6B не вернул данные тайтла")

                chapter_items = _fetch_chapters(client, work_id)
        except SixBApiError as exc:
            raise SourceError(str(exc)) from exc

        if not work_id:
            raise SourceError("Не удалось определить тайтл 6B из ссылки")

        today = jst_today()
        releases: list[ReleaseInfo] = []
        future: list[tuple[date, str]] = []
        for item in chapter_items:
            item_id = str(item.get("id") or "")
            if not item_id:
                continue
            number_label = clean_space(str(item.get("number_label") or ""))
            subtitle = clean_space(str(item.get("subtitle") or ""))
            label = normalize_chapter_label(" ".join(part for part in (number_label, subtitle) if part))
            if not label:
                label = "Спецвыпуск"
            published = parse_iso_to_jst_date(str(item.get("published_at") or ""))
            if published and published > today:
                future.append((published, label))
                continue
            number = parse_chapter_number(label)
            if number is None:
                raw_number = item.get("chapter_number")
                if isinstance(raw_number, (int, float)):
                    number = float(raw_number)
                elif isinstance(raw_number, str):
                    try:
                        number = float(raw_number)
                    except ValueError:
                        number = None
            kind = "regular" if number is not None else "special"
            releases.append(
                ReleaseInfo(
                    external_id=item_id,
                    number=number,
                    label=label,
                    title=subtitle or None,
                    url=f"{BASE_URL}/read/{item_id}",
                    published_at=published,
                    access_status=_access_status(item.get("access")),
                    kind=kind,
                )
            )

        if not releases:
            raise SourceError("На 6B не найдено ни одной вышедшей главы")
        resolve_release_numbers(releases)

        meta = SourceMetadata(
            title_original=clean_space(str(work.get("title") or "")) or None,
            cover_url=_cover_url(work),
            description=clean_space(str(work.get("synopsis") or ""))[:2000] or None,
            update_schedule=_schedule_text(work),
        )

        next_date: date | None = None
        next_label: str | None = None
        raw_next = work.get("next_update_on")
        if isinstance(raw_next, str) and raw_next.strip():
            parsed_next = parse_slash_date(raw_next)
            if parsed_next and parsed_next >= today:
                next_date = parsed_next

        if future:
            future.sort(key=lambda pair: pair[0])
            future_date, future_label = future[0]
            if next_date is None or future_date < next_date:
                next_date = future_date
                next_label = future_label
            elif future_date == next_date:
                next_label = future_label

        if next_date is not None:
            meta.next_release_date = next_date
            if next_label:
                meta.next_release_announcement = f"Анонс: {next_label} — {next_date.strftime('%d.%m.%Y')}"
            else:
                meta.next_release_announcement = f"Анонс: {next_date.strftime('%d.%m.%Y')}"

        return CheckResult(releases=releases, metadata=meta)
