from __future__ import annotations

from .base import BaseDownloader, DownloadError, DownloadOutcome, DownloadRequest


def get_downloader(platform: str) -> BaseDownloader:
    if platform == "nicovideo":
        from .nicovideo import NicoVideoDownloader
        return NicoVideoDownloader()
    if platform == "comicwalker":
        from .comicwalker import ComicWalkerDownloader
        return ComicWalkerDownloader()
    if platform == "pocket":
        from .pocket import PocketDownloader
        return PocketDownloader()
    if platform == "yanmaga":
        from .yanmaga import YanMagaDownloader
        return YanMagaDownloader()
    if platform in ("webry", "kuragebunch", "comicdays"):
        from .gigaviewer import GigaViewerDownloader
        return GigaViewerDownloader()
    if platform == "championcross":
        from .championcross import ChampionCrossDownloader
        return ChampionCrossDownloader()
    raise DownloadError("Скачивание с этой площадки пока не поддерживается")


__all__ = ["BaseDownloader", "DownloadError", "DownloadOutcome", "DownloadRequest", "get_downloader"]
