"""Совместимость: удаление библиотечных подэтапов перевода.

Единая реализация живёт в ``scanlate.library.translation``. Этот модуль
подставляет актуальный корень библиотеки переводчика.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from scanlate.library.translation import STAGE_ALIASES, delete_chapter_stage as _delete_core
from scanlate.translator.services.library_paths import library_root


def delete_chapter_stage(
    chapter_id: int,
    stage: str,
    confirm: bool = False,
    *,
    root: str | Path | None = None,
    to_trash: bool | None = None,
    allow_legacy: bool = False,
) -> Dict[str, Any]:
    """Удаляет clean/translated или весь translation. Без confirm — предпросмотр."""
    return _delete_core(
        chapter_id,
        stage,
        confirm=confirm,
        root=root if root is not None else library_root(),
        to_trash=to_trash,
        allow_legacy=allow_legacy,
    )


__all__ = ["STAGE_ALIASES", "delete_chapter_stage"]
