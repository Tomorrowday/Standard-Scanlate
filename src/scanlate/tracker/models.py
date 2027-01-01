from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def today_local() -> date:
    return date.today()


class UTCDateTime(TypeDecorator):
    """Хранит UTC без tzinfo (особенность SQLite), наружу отдаёт aware-datetime."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class Series(Base):
    __tablename__ = "series"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str | None] = mapped_column(String(36), unique=True, index=True)
    title_original: Mapped[str] = mapped_column(String(500), nullable=False)
    title_ru: Mapped[str | None] = mapped_column(String(500))
    platform: Mapped[str] = mapped_column(String(32), nullable=False, default="other", index=True)
    source_url: Mapped[str] = mapped_column(String(1000), nullable=False, unique=True)
    # Второй официальный источник (например, YanMaga для бесплатных новинок,
    # когда основной Magazine Pocket нужен для старых глав по билету).
    alternate_source_url: Mapped[str | None] = mapped_column(String(1000))
    alternate_platform: Mapped[str | None] = mapped_column(String(32))
    cover_url: Mapped[str | None] = mapped_column(String(1000))
    description: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="ongoing")
    is_tracked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # Ручная дата имеет приоритет над анонсом источника.
    next_release_date: Mapped[date | None] = mapped_column(Date)
    next_release_announced_date: Mapped[date | None] = mapped_column(Date)
    next_release_announcement: Mapped[str | None] = mapped_column(String(500))
    next_release_announced_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    update_schedule: Mapped[str | None] = mapped_column(String(200))

    check_interval_minutes: Mapped[int | None] = mapped_column(Integer)
    last_checked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    last_check_status: Mapped[str | None] = mapped_column(String(16))  # ok | error
    last_check_error: Mapped[str | None] = mapped_column(Text)

    # Автоматически скачивать новые бесплатные главы при выходе.
    auto_download_new: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # Очередь автоскачивания (JSON-список id глав): одновременно ставим
    # в работу только одну задачу скачивания на серию.
    auto_download_queue: Mapped[str | None] = mapped_column(Text)
    # Состояние пуллинга ожидаемой главы в день выхода.
    release_poll_date: Mapped[date | None] = mapped_column(Date)
    release_poll_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    # Архив: тайтл не удаляется, а выносится в отдельный подраздел внизу списка.
    archived: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    # Пользовательский порядок в разделе «Тайтлы».
    sort_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    # Быстрая ссылка на семейство Lib (MangaLib / HentaiLib / SlashLib — взаимоисключающие).
    lib_url: Mapped[str | None] = mapped_column(String(1000))
    # Отдельная быстрая ссылка на Shikimori (домен может меняться, не ограничиваем).
    shikimori_url: Mapped[str | None] = mapped_column(String(1000))

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    chapters: Mapped[list["Chapter"]] = relationship(
        back_populates="series", cascade="all, delete-orphan", passive_deletes=True
    )


class Chapter(Base):
    __tablename__ = "chapters"
    __table_args__ = (
        UniqueConstraint("series_id", "external_id", name="uq_chapter_series_external"),
        UniqueConstraint("series_id", "kind", "number", name="uq_chapter_series_number_kind"),
        Index("ix_chapters_series_released", "series_id", "released"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str | None] = mapped_column(String(36), unique=True, index=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    external_id: Mapped[str | None] = mapped_column(String(255))
    number: Mapped[float | None] = mapped_column(Float)
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    title: Mapped[str | None] = mapped_column(String(500))
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="regular")
    official_url: Mapped[str | None] = mapped_column(String(1000))
    # Ссылка на тот же эпизод на втором источнике — запасной вариант для скачивания.
    fallback_url: Mapped[str | None] = mapped_column(String(1000))
    released: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    released_at: Mapped[date | None] = mapped_column(Date)
    first_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

    downloaded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    downloaded_at: Mapped[date | None] = mapped_column(Date)
    translated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    translated_at: Mapped[date | None] = mapped_column(Date)
    published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    published_at: Mapped[date | None] = mapped_column(Date)
    published_note: Mapped[str | None] = mapped_column(Text)

    access_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unknown")
    raw_status: Mapped[str] = mapped_column(String(16), nullable=False, default="none")
    raw_path: Mapped[str | None] = mapped_column(String(2000))
    raw_pages: Mapped[int | None] = mapped_column(Integer)
    raw_downloaded_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    raw_source: Mapped[str | None] = mapped_column(String(16))  # downloader | manual
    raw_error: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    series: Mapped[Series] = relationship(back_populates="chapters")


class Volume(Base):
    """Том серии в библиотеке: папка с исходными страницами до разбиения на главы.

    Хранится в ``<library_root>/series/<серия>/volumes/<том>/raw`` и может
    проходить апскейл/ретушь прямо над томом, после чего разбивается на главы.
    """

    __tablename__ = "volumes"
    __table_args__ = (Index("ix_volumes_series", "series_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    uid: Mapped[str | None] = mapped_column(String(36), unique=True, index=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[float | None] = mapped_column(Float)
    label: Mapped[str] = mapped_column(String(500), nullable=False)
    folder_path: Mapped[str | None] = mapped_column(String(2000))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class CheckRun(Base):
    __tablename__ = "check_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False, index=True
    )
    checked_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    ok: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    new_chapters: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (Index("ix_jobs_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(String(32), nullable=False)  # check_series | download_chapter
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    series_id: Mapped[int | None] = mapped_column(ForeignKey("series.id", ondelete="SET NULL"), index=True)
    chapter_id: Mapped[int | None] = mapped_column(
        ForeignKey("chapters.id", ondelete="SET NULL"), index=True
    )
    payload: Mapped[str | None] = mapped_column(Text)  # JSON
    progress: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    message: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)


class AppSetting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class SeriesLink(Base):
    """Связь канонической серии библиотеки с серией трекера и тайтлом переводчика."""

    __tablename__ = "series_links"

    series_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    tracker_series_id: Mapped[int] = mapped_column(
        ForeignKey("series.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    translator_title_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)


class ChapterLink(Base):
    """Связь канонической главы библиотеки с главой трекера и главой переводчика."""

    __tablename__ = "chapter_links"

    chapter_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    series_uid: Mapped[str] = mapped_column(
        String(36), ForeignKey("series_links.series_uid", ondelete="CASCADE"), nullable=False, index=True
    )
    tracker_chapter_id: Mapped[int] = mapped_column(
        ForeignKey("chapters.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    translator_chapter_id: Mapped[int] = mapped_column(Integer, nullable=False, unique=True)


class StageState(Base):
    """Состояние этапа обработки главы (raw/retouch/upscale/translation/...)."""

    __tablename__ = "stage_states"

    chapter_uid: Mapped[str] = mapped_column(String(36), primary_key=True)
    stage: Mapped[str] = mapped_column(String(32), primary_key=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    source_fingerprint: Mapped[str | None] = mapped_column(String(128))
    details_json: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
