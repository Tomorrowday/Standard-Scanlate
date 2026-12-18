"""Корзина библиотеки: безопасное перемещение удаляемых файлов в `.trash`.

Корзина живёт внутри корня библиотеки (`<library_root>/.trash`), поэтому
перемещение выполняется в пределах одного тома и не требует копирования.
Содержимое `.trash` не участвует в сканировании серий/глав и в учёте размеров
этапов; очистить корзину можно явно через API/интерфейс.
"""
from __future__ import annotations

import os
import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

TRASH_DIR_NAME = ".trash"


def trash_root(root: str | Path) -> Path:
    return Path(root).expanduser().resolve(strict=False) / TRASH_DIR_NAME


def ensure_trash_dir(root: str | Path) -> Path:
    from .core import ensure_within_root, library_root_dir

    base = library_root_dir(root)
    path = base / TRASH_DIR_NAME
    path.mkdir(parents=True, exist_ok=True)
    return ensure_within_root(path, base)


def _trash_name(original: Path) -> str:
    from .core import sanitize_name

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe = sanitize_name(original.name, max_len=80)
    return f"{stamp}-{uuid.uuid4().hex[:8]}-{safe}"


def move_to_trash(path: str | Path, root: str | Path) -> dict[str, Any]:
    """Переместить файл или папку в `<root>/.trash` и вернуть сводку."""
    from .core import _fs, ensure_within_root, tree_stats

    root_path = Path(root).expanduser().resolve(strict=False)
    target = ensure_within_root(path, root_path)
    trash = ensure_trash_dir(root_path)
    if target == root_path or target == trash or target.parent == trash:
        raise ValueError(f"Нельзя переместить в корзину корень библиотеки или саму корзину: {target}")
    stats = tree_stats(target)
    if not target.exists():
        return {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
    destination = trash / _trash_name(target)
    counter = 2
    while destination.exists():
        destination = trash / f"{_trash_name(target)}-{counter}"
        counter += 1
    try:
        os.replace(_fs(target), _fs(destination))
    except OSError:
        shutil.move(_fs(target), _fs(destination))
    return {
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "removed": True,
        "trashed_path": str(destination),
    }


def list_trash(root: str | Path) -> list[dict[str, Any]]:
    from .core import _fs, tree_stats

    base = trash_root(root)
    if not base.is_dir():
        return []
    items: list[dict[str, Any]] = []
    try:
        children = sorted(base.iterdir(), key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    for child in children:
        stats = tree_stats(child)
        try:
            mtime = datetime.fromtimestamp(os.path.getmtime(_fs(child)), timezone.utc)
            moved_at = mtime.isoformat(timespec="seconds")
        except OSError:
            moved_at = None
        items.append(
            {
                "name": child.name,
                "path": str(child),
                "files": int(stats["files"]),
                "bytes": int(stats["bytes"]),
                "moved_at": moved_at,
            }
        )
    return items


def trash_overview(root: str | Path) -> dict[str, Any]:
    from .core import tree_stats

    path = trash_root(root)
    stats = tree_stats(path)
    items = list_trash(root)
    return {
        "path": str(path),
        "exists": bool(stats["exists"]),
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "entries": len(items),
        "items": items,
    }


def empty_trash(root: str | Path) -> dict[str, Any]:
    """Очистить корзину библиотеки (папка `.trash` остаётся)."""
    from .core import _fs, ensure_within_root, tree_stats

    root_path = Path(root).expanduser().resolve(strict=False)
    path = trash_root(root_path)
    ensure_within_root(path, root_path)
    stats = tree_stats(path)
    removed_files = 0
    removed_bytes = 0
    if not path.is_dir():
        return {"removed": False, "files": 0, "bytes": 0, "freed_bytes": 0}
    for child in list(path.iterdir()):
        child_stats = tree_stats(child)
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(_fs(child))
            else:
                os.unlink(_fs(child))
        except OSError:
            continue
        removed_files += int(child_stats["files"])
        removed_bytes += int(child_stats["bytes"])
    return {
        "removed": removed_files > 0 or int(stats["files"]) > 0,
        "files": removed_files,
        "bytes": removed_bytes,
        "freed_bytes": removed_bytes,
    }
