from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from threading import Lock
from typing import Any, Iterator

from ..config import Config


class SourceError(Exception):
    """Площадку не удалось разобрать или она недоступна."""


@dataclass
class ReleaseInfo:
    external_id: str
    number: float | None
    label: str
    title: str | None
    url: str
    published_at: date | None
    access_status: str = "unknown"
    kind: str = "regular"
    fallback_url: str | None = None


@dataclass
class SourceMetadata:
    title_original: str | None = None
    cover_url: str | None = None
    description: str | None = None
    next_release_date: date | None = None
    next_release_announcement: str | None = None
    update_schedule: str | None = None


@dataclass
class CheckResult:
    releases: list[ReleaseInfo] = field(default_factory=list)
    metadata: SourceMetadata = field(default_factory=SourceMetadata)


def resolve_release_numbers(releases: list[ReleaseInfo]) -> None:
    """Уточняет номера глав по всему списку (части с кружком в названии)."""
    from ..parsing import resolve_chapter_numbers

    numbers = resolve_chapter_numbers([release.label for release in releases])
    for release, number in zip(releases, numbers):
        release.number = number


@dataclass
class AdapterContext:
    config: Config
    settings: dict[str, Any]
    browser_lock: Lock

    @contextmanager
    def browser(self, headless: bool | None = None, viewport: dict[str, int] | None = None) -> Iterator[Any]:
        from .browser import open_browser

        use_headless = self.settings.get("browser_headless", True) if headless is None else headless
        with self.browser_lock:
            with open_browser(
                profile_dir=str(self.settings["browser_profile_dir"]),
                headless=bool(use_headless),
                viewport=viewport,
            ) as browser_context:
                yield browser_context
