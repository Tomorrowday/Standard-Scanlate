"""Каталог новинок и анонсов: парсинг внешних площадок (Shikimori, MangaDex)."""

from .api import router as discovery_router

__all__ = ["discovery_router"]
