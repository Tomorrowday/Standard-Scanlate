"""Операции над единственным комплектом исходников raw.

Ретушь и апскейл заменяют страницы прямо в ``raw/``. Здесь же живёт
однократное сворачивание старых папок ``retouch/``/``upscale/`` в ``raw/``.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from . import paths as structure
from .core import set_sidecar_operation


def _unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem, suffix = path.stem, path.suffix
    counter = 2
    while True:
        candidate = path.with_name(f"{stem}_{counter}{suffix}")
        if not candidate.exists():
            return candidate
        counter += 1


def _move_to_conflicts(base: Path, src: Path, tag: str) -> None:
    if not src.exists():
        return
    conflict_root = base / ".migration_conflicts"
    conflict_root.mkdir(parents=True, exist_ok=True)
    dst = _unique_path(conflict_root / f"{tag}{src.suffix if src.is_file() else ''}")
    try:
        os.replace(str(src), str(dst))
    except OSError:
        try:
            shutil.move(str(src), str(dst))
        except Exception:  # noqa: BLE001
            pass


def consolidate_source_dirs(entity_dir: str | Path) -> dict[str, Any]:
    """Сворачивает legacy-папки retouch/upscale в единственную raw.

    Возвращает карту старых путей страниц на новые (для обновления ссылок в БД)
    и флаги выполненных операций. Функция идемпотентна.
    """
    base = Path(entity_dir)
    if not base.is_dir():
        return {"changed": False, "operations": {"retouch": False, "upscale": False}, "path_map": {}}

    ops = structure.read_operations(base)
    legacy_files: dict[str, list[Path]] = {}
    for stage in ("retouch", "upscale"):
        files = structure.list_images(base / stage)
        if files:
            legacy_files[stage] = files
            ops[stage] = True

    raw_files = structure.list_images(base / "raw")
    if not legacy_files:
        return {"changed": False, "operations": ops, "path_map": {}}

    priority = {"upscale": 2, "retouch": 1, "raw": 0}
    candidates: list[tuple[str, list[Path], Path]] = []
    if raw_files:
        candidates.append(("raw", raw_files, base / "raw"))
    for stage, files in legacy_files.items():
        candidates.append((stage, files, base / stage))
    best_stage, best_files, best_dir = max(
        candidates,
        key=lambda item: (len(item[1]), structure.image_area(item[1][0]), priority.get(item[0], 0)),
    )

    old_sources: list[tuple[str, list[Path]]] = []
    if raw_files:
        old_sources.append(("raw", raw_files))
    for stage, files in legacy_files.items():
        old_sources.append((stage, files))

    path_map: dict[str, str] = {}
    if best_stage != "raw":
        if raw_files:
            _move_to_conflicts(base, base / "raw", "raw")
        try:
            os.replace(str(best_dir), str(base / "raw"))
        except OSError:
            shutil.move(str(best_dir), str(base / "raw"))

    # Остальные legacy-папки (не выбранные как лучший источник) убираем из
    # рабочих путей, сохраняя в скрытой папке конфликтов.
    for stage in ("retouch", "upscale"):
        legacy_dir = base / stage
        if stage != best_stage and legacy_dir.exists():
            _move_to_conflicts(base, legacy_dir, stage)

    new_files = structure.list_images(base / "raw")
    # Сопоставляем старые страницы с новыми по порядку, если количество совпало;
    # иначе — по совпадению stem.
    new_by_stem = {p.stem.casefold(): p for p in new_files}
    for _stage, files in old_sources:
        for index, src in enumerate(files):
            dst: Path | None = None
            if len(files) == len(new_files) and index < len(new_files):
                dst = new_files[index]
            else:
                dst = new_by_stem.get(src.stem.casefold())
            if dst is not None:
                path_map[str(src)] = str(dst)

    for stage in ("retouch", "upscale"):
        if legacy_files.get(stage) or ops.get(stage):
            ops[stage] = bool(ops.get(stage) or legacy_files.get(stage))
            set_sidecar_operation(base, stage, True)

    return {"changed": True, "operations": ops, "path_map": path_map}


def snapshot_old_raw(entity_dir: str | Path, backup_dir: str | Path) -> None:
    """Сохранить текущие файлы raw в резервную папку перед заменой."""
    src = Path(entity_dir) / "raw"
    dst = Path(backup_dir)
    if not src.is_dir():
        return
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    shutil.copytree(src, dst)


__all__ = ["consolidate_source_dirs", "snapshot_old_raw"]
