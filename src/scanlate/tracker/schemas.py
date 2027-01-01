from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

Platform = Literal[
    "yanmaga",
    "comicdays",
    "comicwalker",
    "nicovideo",
    "pocket",
    "webry",
    "kuragebunch",
    "championcross",
    "6b",
    "jumpplus",
    "tonarinoyj",
    "other",
]
SeriesStatus = Literal["ongoing", "completed", "hiatus"]


class SeriesCreate(BaseModel):
    title_original: str = Field(min_length=1, max_length=500)
    title_ru: str | None = Field(default=None, max_length=500)
    source_url: str = Field(min_length=8, max_length=1000)
    alternate_source_url: str | None = Field(default=None, max_length=1000)
    platform: Platform | None = None
    alternate_platform: Platform | None = None
    cover_url: str | None = None
    description: str | None = None
    notes: str | None = None
    status: SeriesStatus = "ongoing"
    is_tracked: bool = True
    auto_download_new: bool = False
    archived: bool = False
    lib_url: str | None = Field(default=None, max_length=1000)
    shikimori_url: str | None = Field(default=None, max_length=1000)
    next_release_date: date | None = None
    check_interval_minutes: int | None = Field(default=None, ge=10, le=1440)

    @field_validator("title_original", "source_url")
    @classmethod
    def _strip_required(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Поле не может быть пустым")
        return value

    @field_validator("source_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        return value

    @field_validator("alternate_source_url")
    @classmethod
    def _alternate_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("Дополнительная ссылка должна начинаться с http:// или https://")
        return value

    @field_validator("title_ru", "cover_url", "description", "notes")
    @classmethod
    def _blank_to_none(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("lib_url", "shikimori_url")
    @classmethod
    def _external_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        return value


class SeriesUpdate(BaseModel):
    title_original: str | None = Field(default=None, min_length=1, max_length=500)
    title_ru: str | None = Field(default=None, max_length=500)
    source_url: str | None = None
    alternate_source_url: str | None = None
    platform: Platform | None = None
    alternate_platform: Platform | None = None
    cover_url: str | None = None
    description: str | None = None
    notes: str | None = None
    status: SeriesStatus | None = None
    is_tracked: bool | None = None
    auto_download_new: bool | None = None
    archived: bool | None = None
    lib_url: str | None = Field(default=None, max_length=1000)
    shikimori_url: str | None = Field(default=None, max_length=1000)
    next_release_date: date | None = None
    check_interval_minutes: int | None = Field(default=None, ge=10, le=1440)

    @field_validator("source_url")
    @classmethod
    def _source_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        return value

    @field_validator("alternate_source_url")
    @classmethod
    def _alternate_source_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("Дополнительная ссылка должна начинаться с http:// или https://")
        return value

    @field_validator("title_original")
    @classmethod
    def _title_not_blank(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("Название не может быть пустым")
        return value.strip() if value is not None else None

    @field_validator("lib_url", "shikimori_url")
    @classmethod
    def _external_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not value.startswith(("http://", "https://")):
            raise ValueError("Ссылка должна начинаться с http:// или https://")
        return value


class SeriesOrderUpdate(BaseModel):
    ids: list[int] = Field(min_length=1)


class ChapterCreate(BaseModel):
    number: float | None = Field(default=None, ge=0)
    title: str | None = Field(default=None, max_length=500)
    label: str | None = Field(default=None, max_length=500)
    official_url: str | None = None
    released: bool = True
    released_at: date | None = None
    downloaded: bool = False
    translated: bool = False
    published: bool = False
    published_note: str | None = None


class ChapterUpdate(BaseModel):
    number: float | None = Field(default=None, ge=0)
    title: str | None = Field(default=None, max_length=500)
    label: str | None = Field(default=None, max_length=500)
    kind: Literal["regular", "special"] | None = None
    released: bool | None = None
    released_at: date | None = None
    downloaded: bool | None = None
    downloaded_at: date | None = None
    translated: bool | None = None
    translated_at: date | None = None
    published: bool | None = None
    published_at: date | None = None
    published_note: str | None = None


class DownloadOptions(BaseModel):
    # Перекачать raw поверх уже существующей папки главы (не создавая дубль).
    # После успешного скачивания глава всегда подключается к переводу.
    overwrite: bool = False


class AttachRawRequest(BaseModel):
    path: str = Field(min_length=1)


class ImportTextRequest(BaseModel):
    text: str = Field(min_length=1)


class ImportApplyRequest(ImportTextRequest):
    enqueue_checks: bool = True


class SettingsUpdate(BaseModel):
    library_root: str | None = None
    raw_dir: str | None = None
    browser_profile_dir: str | None = None
    check_interval_minutes: int | None = None
    scan_mode: Literal["on_start", "daily", "weekly", "interval"] | None = None
    release_poll_interval_minutes: int | None = None
    browser_headless: bool | None = None
    delete_to_trash: bool | None = None


class BrowserOpenRequest(BaseModel):
    url: str = Field(min_length=8)


class CheckChapterRequest(BaseModel):
    chapter_id: int
