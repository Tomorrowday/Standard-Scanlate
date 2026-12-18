"""Перенос папки проекта при смене рабочего названия тайтла.

Обновляет путь папки на диске, все пути в единой БД (chapters.raw_path,
volumes.folder_path, translator_titles/translator_chapters.folder_path,
pages.file_path/clean_path) и series.json. При ошибке возвращает папку и
изменения БД назад (транзакция вызывающего слоя откатывается исключением).
"""
from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from scanlate.tracker.errors import ConflictError, NotFoundError
from scanlate.tracker.models import Chapter, Series, Volume

from . import paths as structure
from .core import (
    LibraryError,
    _fs,
    _norm_key,
    _resolve_series_dir,
    ensure_tmp_dir,
    ensure_uid,
    is_within,
    now_iso,
    read_json,
    sanitize_name,
    scan_library,
    write_json_atomic,
)


def _rename_dir(source: Path, target: Path) -> None:
    """Переименовать папку, переждав кратковременную блокировку Windows.

    Проводник, антивирус или отдающий файл запрос могут ненадолго удерживать
    handle внутри папки, из-за чего MoveFileEx возвращает WinError 5/32. Несколько
    повторов с небольшой задержкой снимают такие транзиентные блокировки.
    """
    attempts = 8 if os.name == "nt" else 2
    delay = 0.05
    source_fs = _fs(source)
    target_fs = _fs(target)
    for attempt in range(attempts):
        try:
            # Для каталогов используем rename без MOVEFILE_REPLACE_EXISTING:
            # занятое имя проверено заранее, а replace на каталогах Windows
            # может отдавать Access denied.
            os.rename(source_fs, target_fs)
            return
        except OSError as exc:
            transient = isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32)
            if not transient or attempt == attempts - 1:
                raise
            time.sleep(delay)
            delay = min(delay * 2, 0.5)


def _rebase(value: str | None, old_dir: Path, new_dir: Path) -> str | None:
    if not value:
        return value
    try:
        if not is_within(value, old_dir):
            return value
        rel = Path(value).resolve(strict=False).relative_to(old_dir.resolve(strict=False))
        return str(new_dir / rel)
    except (ValueError, OSError):
        return value


def rename_series_folder(
    session: Session,
    root: str | Path,
    series: Series,
    new_name: str,
) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve(strict=False)
    series_root = root_path / "series"
    if not series_root.is_dir():
        return {"renamed": False, "reason": "series_root_missing"}
    index = scan_library(root_path)
    old_dir = _resolve_series_dir(root_path, index, series, create=False)
    existing = old_dir.is_dir()
    proposed = sanitize_name(new_name)
    if not proposed or proposed == "Без названия":
        raise LibraryError("Некорректное рабочее название для папки проекта")
    if not existing:
        # Папка ещё не создана: просто запомним актуальное название в переводчике.
        from scanlate.translator.models import TranslatorTitle

        title = session.scalar(
            select(TranslatorTitle).where(TranslatorTitle.canonical_series_id == series.id)
        )
        if title is not None:
            title.name = new_name
        return {"renamed": False, "reason": "folder_missing"}
    if old_dir.name == proposed:
        return {"renamed": False, "reason": "name_unchanged", "path": str(old_dir)}
    target = series_root / proposed
    # Занятое имя (включая регистр Windows) не перезаписываем.
    for child in series_root.iterdir():
        if _norm_key(child) == _norm_key(old_dir):
            continue
        if child.name.casefold() == proposed.casefold():
            raise ConflictError(
                f"Папка «{proposed}» уже занята другим проектом: {child}"
            )
    if target.exists() and _norm_key(target) != _norm_key(old_dir):
        raise ConflictError(f"Папка «{proposed}» уже существует: {target}")

    ensure_uid(session, series)
    source = old_dir
    temp: Path | None = None
    try:
        # На Windows переименование только регистра делаем через временное имя.
        if _norm_key(target) == _norm_key(old_dir) and target.name != old_dir.name:
            temp = series_root / f".rename-{uuid.uuid4().hex[:10]}"
            _rename_dir(source, temp)
            source = temp
        _rename_dir(source, target)
    except OSError as exc:
        if temp is not None and temp.exists() and not old_dir.exists():
            try:
                _rename_dir(temp, old_dir)
            except OSError:
                pass
        raise LibraryError(
            f"Не удалось переименовать папку проекта: {exc}. "
            "Закройте проводник, просмотрщик изображений и открытые проекты переводчика, "
            "которые могут использовать эту папку, затем повторите."
        ) from exc

    try:
        session.flush()
        old_str, new_str = str(old_dir), str(target)
        # series.json (и при необходимости другие sidecar-файлы).
        series_side_path = target / "series.json"
        side = read_json(series_side_path)
        side = dict(side) if isinstance(side, dict) else {}
        side.update(
            {
                "name": new_name,
                "title_original": series.title_original,
                "title_ru": series.title_ru,
                "slug": target.name,
                "updated_at": now_iso(),
            }
        )
        write_json_atomic(series_side_path, side, tmp_dir=ensure_tmp_dir(root_path))

        # Пути в БД.
        for chapter in session.scalars(select(Chapter)).all():
            new_raw = _rebase(chapter.raw_path, old_dir, target)
            if new_raw != chapter.raw_path:
                chapter.raw_path = new_raw
        for volume in session.scalars(select(Volume)).all():
            new_folder = _rebase(volume.folder_path, old_dir, target)
            if new_folder != volume.folder_path:
                volume.folder_path = new_folder
        try:
            from scanlate.translator.models import Page, TranslatorChapter, TranslatorTitle

            for title in session.scalars(select(TranslatorTitle)).all():
                new_folder = _rebase(title.folder_path, old_dir, target)
                if new_folder != title.folder_path:
                    title.folder_path = new_folder
                if int(title.canonical_series_id or 0) == int(series.id):
                    title.name = new_name
            for tch in session.scalars(select(TranslatorChapter)).all():
                new_folder = _rebase(tch.folder_path, old_dir, target)
                if new_folder != tch.folder_path:
                    tch.folder_path = new_folder
            for page in session.scalars(select(Page)).all():
                new_file = _rebase(page.file_path, old_dir, target)
                new_clean = _rebase(page.clean_path, old_dir, target)
                if new_file != page.file_path:
                    page.file_path = new_file
                if new_clean != page.clean_path:
                    page.clean_path = new_clean
        except Exception:
            raise
        session.flush()
    except Exception:
        # Возвращаем папку на место; БД откатится транзакцией вызывающего слоя.
        try:
            if target.exists():
                if old_dir.name != target.name and _norm_key(old_dir) == _norm_key(target):
                    back = series_root / f".rename-back-{uuid.uuid4().hex[:10]}"
                    _rename_dir(target, back)
                    _rename_dir(back, old_dir)
                elif not old_dir.exists():
                    _rename_dir(target, old_dir)
        except OSError:
            pass
        raise
    return {
        "renamed": True,
        "old_path": old_str,
        "new_path": new_str,
    }


__all__ = ["rename_series_folder"]
