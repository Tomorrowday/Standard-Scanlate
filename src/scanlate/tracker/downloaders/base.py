from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..sources.base import AdapterContext

ProgressCallback = Callable[[float, str], None]


class DownloadError(Exception):
    pass


@dataclass
class DownloadRequest:
    series_id: int
    series_title: str
    chapter_id: int
    platform: str
    external_id: str | None
    chapter_url: str | None
    series_url: str
    number: float | None
    label: str
    context: AdapterContext


@dataclass
class DownloadOutcome:
    pages: int
    adapter: str
    warnings: list[str] = field(default_factory=list)


class BaseDownloader:
    name = "base"

    def download(self, request: DownloadRequest, target_dir: Path, progress: ProgressCallback) -> DownloadOutcome:
        raise NotImplementedError
