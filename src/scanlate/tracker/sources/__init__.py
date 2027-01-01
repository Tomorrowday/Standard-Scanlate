from __future__ import annotations

from .base import AdapterContext, CheckResult, ReleaseInfo, SourceError, SourceMetadata


def get_adapter(platform: str):
    if platform == "yanmaga":
        from .yanmaga import YanMagaAdapter
        return YanMagaAdapter()
    if platform == "comicwalker":
        from .comicwalker import ComicWalkerAdapter
        return ComicWalkerAdapter()
    if platform == "nicovideo":
        from .nicovideo import NicoVideoAdapter
        return NicoVideoAdapter()
    if platform == "pocket":
        from .pocket import PocketAdapter
        return PocketAdapter()
    if platform in ("webry", "kuragebunch", "comicdays", "jumpplus", "tonarinoyj"):
        from .gigaviewer import GigaViewerAdapter
        return GigaViewerAdapter(platform)
    if platform == "championcross":
        from .championcross import ChampionCrossAdapter
        return ChampionCrossAdapter()
    if platform == "6b":
        from .sixb import SixBAdapter
        return SixBAdapter()
    raise SourceError("Для этой площадки мониторинг пока не поддерживается")


__all__ = [
    "AdapterContext",
    "CheckResult",
    "ReleaseInfo",
    "SourceError",
    "SourceMetadata",
    "get_adapter",
]
