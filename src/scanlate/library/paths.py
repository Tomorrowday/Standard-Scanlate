"""Единый сервис путей главы и её этапов.

Каноническая раскладка папки главы::

    <chapter_dir>/
      chapter.json          # sidecar (UID, связи, сводка этапов)
      raw/                  # ЕДИНСТВЕННЫЙ рабочий комплект исходников
      clean/                # результат клина текста переводчика (производное)
      translated/           # запечённые переведённые страницы (производное)

Ретушь и апскейл — это операции над файлами ``raw/``: результат заменяет
исходные страницы прямо в ``raw/``, а факт выполнения хранится в метаданных
(``operations`` в sidecar и ``stage_states`` в БД), без отдельных папок
``retouch/`` и ``upscale/``.

Старые папки ``translation/``, ``retouch/``, ``upscale/`` и ``final/``
читаются как legacy и сворачиваются миграцией.
"""
from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Sequence

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}

CANONICAL_SOURCE_STAGES = ("raw",)
LEGACY_SOURCE_STAGES = ("upscale", "retouch")
CANONICAL_CHAPTER_DIRS = ("raw", "clean", "translated")
LEGACY_CHAPTER_DIRS = ("retouch", "upscale", "final")
TRANSLATION_SUBDIRS = ("clean", "translated")
KNOWN_STAGE_DIRS = set(CANONICAL_CHAPTER_DIRS) | set(LEGACY_CHAPTER_DIRS) | {"translation"}
# В новой модели весь готовый комплект страниц лежит в raw.
TRANSLATION_SOURCE_PRIORITY = ("raw",)


def natural_key(value: str) -> list[tuple[int, Any]]:
    parts = re.split(r"(\d+)", str(value))
    return [(0, int(part)) if part.isdigit() else (1, part.casefold()) for part in parts if part]


def list_images(directory: str | Path) -> list[Path]:
    """Изображения прямо в папке (без рекурсии, скрытые файлы игнорируются)."""
    path = Path(directory)
    if not path.is_dir():
        return []
    try:
        files = [
            p
            for p in path.iterdir()
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in IMAGE_EXTENSIONS
        ]
    except OSError:
        return []
    files.sort(key=lambda p: natural_key(p.name))
    return files


def has_images(directory: str | Path) -> bool:
    return bool(list_images(directory))


def find_chapter_root(path: str | Path) -> Path | None:
    """Находит корень главы по файлу/папке любого этапа (canonical или legacy)."""
    raw = Path(path).expanduser()
    try:
        current = raw if raw.is_dir() else raw.parent
    except OSError:
        return None
    visited = 0
    while visited < 16:
        visited += 1
        if (current / "chapter.json").is_file():
            return current
        name = current.name.casefold()
        parent = current.parent
        if name == "translation" and parent != current:
            # chapter/translation/...
            if (parent / "chapter.json").is_file() or parent.parent.name.casefold() == "chapters":
                return parent
        if name in ("clean", "translated") and parent.name.casefold() == "translation":
            grand = parent.parent
            if (grand / "chapter.json").is_file() or grand.parent.name.casefold() == "chapters":
                return grand
        if name in KNOWN_STAGE_DIRS and parent != current:
            if (parent / "chapter.json").is_file() or parent.parent.name.casefold() == "chapters":
                return parent
            # Файл этапа в папке без sidecar (старые/ручные данные).
            if name in ("raw", "retouch", "upscale", "translation") and parent.parent.name.casefold() == "chapters":
                return parent
        if name == "chapters" or (current / "series.json").is_file():
            return None
        if parent == current:
            break
        current = parent
    return None


def chapter_translation_dir(chapter_dir: str | Path) -> Path:
    return Path(chapter_dir) / "translation"


def _legacy_layout_signals(chapter_dir: Path) -> bool:
    trans = chapter_dir / "translation"
    if not trans.is_dir():
        return False
    if has_images(trans):
        return True
    return (trans / "clean").is_dir() or (trans / "translated").is_dir()


def has_canonical_sources(chapter_dir: str | Path) -> bool:
    base = Path(chapter_dir)
    return has_images(base / "raw")


def has_any_sources(chapter_dir: str | Path) -> bool:
    base = Path(chapter_dir)
    if has_images(base / "raw"):
        return True
    return any(has_images(base / stage) for stage in LEGACY_SOURCE_STAGES) or bool(
        legacy_translation_root_pages(base)
    )


def is_legacy_layout(chapter_dir: str | Path) -> bool:
    """Legacy: исходники лежат в корне translation (или clean/translated внутри него),
    либо старые отдельные папки retouch/upscale вместо raw."""
    base = Path(chapter_dir)
    if any(has_images(base / stage) for stage in LEGACY_SOURCE_STAGES):
        return True
    if (base / "translation").is_dir():
        return True
    return (not has_canonical_sources(base)) and _legacy_layout_signals(base)


def read_operations(entity_dir: str | Path) -> dict[str, bool]:
    """Флаги выполненных операций над raw из chapter.json/volume.json."""
    import json

    base = Path(entity_dir)
    for name in ("chapter.json", "volume.json"):
        path = base / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            ops = data.get("operations")
            if isinstance(ops, dict):
                return {key: bool(ops.get(key)) for key in ("retouch", "upscale")}
            # Очень старые sidecar: stages.retouch/upscale как булевы флаги.
            stages = data.get("stages")
            if isinstance(stages, dict):
                return {
                    key: bool(stages.get(key))
                    for key in ("retouch", "upscale")
                }
        break
    return {"retouch": False, "upscale": False}


def resolve_translation_subdir(chapter_dir: str | Path, kind: str) -> Path:
    """Папка clean/translated переводчика с учётом canonical и legacy раскладок.

    Для чтения: существующая legacy-папка внутри translation важнее.
    Для записи (папки ещё нет): canonical глава получает ``<chapter>/clean``,
    legacy глава (исходники в translation) — ``translation/clean``.
    """
    if kind not in TRANSLATION_SUBDIRS:
        raise ValueError(f"Неизвестная подпапка перевода: {kind}")
    base = Path(chapter_dir)
    canonical = base / kind
    legacy = base / "translation" / kind
    # ???????????? ????? ?? ?????? ????? ?????? ???????????? legacy-?????.
    if canonical.is_dir():
        return canonical
    if legacy.is_dir():
        return legacy
    # ????? ????? ?????? ????? clean/translated ????? ? raw.
    return canonical


def chapter_clean_dir(chapter_dir: str | Path) -> Path:
    return resolve_translation_subdir(chapter_dir, "clean")


def chapter_translated_dir(chapter_dir: str | Path) -> Path:
    return resolve_translation_subdir(chapter_dir, "translated")


def legacy_translation_root_pages(chapter_dir: str | Path) -> list[Path]:
    """Исходные страницы, лежащие прямо в translation/ (legacy и текущие старые проекты)."""
    return list_images(Path(chapter_dir) / "translation")


def image_dimensions(path: str | Path | None) -> tuple[int, int] | None:
    """Размеры изображения в пикселях (без полной загрузки; None при ошибке)."""
    if not path:
        return None
    try:
        from PIL import Image

        with Image.open(path) as image:
            return int(image.width), int(image.height)
    except Exception:
        return None


def image_area(path: str | Path | None) -> int:
    dims = image_dimensions(path)
    return int(dims[0]) * int(dims[1]) if dims else 0


def clean_path_matches_source(clean_path: str | Path | None, source_path: str | Path | None) -> bool:
    """Совпадает ли разрешение клина с исходником страницы.

    Если страница была переведена на апскейл/ретушь другого разрешения,
    старый clean_path от низкого скана не должен использоваться как основа.
    """
    if not clean_path:
        return False
    clean = Path(clean_path)
    if not clean.is_file():
        return False
    source = Path(source_path) if source_path else None
    if source is None or not source.is_file():
        return True
    clean_dims = image_dimensions(clean)
    source_dims = image_dimensions(source)
    if clean_dims is None or source_dims is None:
        return True
    return clean_dims == source_dims


def chapter_source_pages(
    chapter_dir: str | Path,
    *,
    priority: Sequence[str] = TRANSLATION_SOURCE_PRIORITY,
) -> tuple[str | None, Path | None, list[Path]]:
    """Текущий комплект страниц-источников главы.

    Канон — ``raw/``. Для совместимости со старыми главами, ещё не свёрнутыми
    миграцией, читаются и отдельные папки ``retouch/``/``upscale/`` (более
    высокий приоритет) и legacy-исходники в корне ``translation/``.
    """
    base = Path(chapter_dir)
    if tuple(priority) == tuple(TRANSLATION_SOURCE_PRIORITY):
        # Старые отдельные этапы, если миграция ещё не выполнена.
        for stage in ("retouch", "upscale"):
            files = list_images(base / stage)
            if files:
                return stage, base / stage, files
        raw_files = list_images(base / "raw")
        if raw_files:
            return "raw", base / "raw", raw_files
        legacy = legacy_translation_root_pages(base)
        if legacy:
            return "translation", base / "translation", legacy
        return None, None, []
    for stage in priority:
        if stage in ("retouch", "upscale"):
            files = list_images(base / stage)
            if files:
                return stage, base / stage, files
        if stage == "raw":
            files = list_images(base / "raw")
            if files:
                return "raw", base / "raw", files
    for stage in ("retouch", "upscale"):
        files = list_images(base / stage)
        if files:
            return stage, base / stage, files
    legacy = legacy_translation_root_pages(base)
    if legacy:
        return "translation", base / "translation", legacy
    return None, None, []


def chapter_layout(chapter_dir: str | Path) -> str:
    """``canonical`` | ``legacy`` | ``empty``/``mixed`` для диагностики и API."""
    base = Path(chapter_dir)
    if not base.is_dir():
        return "empty"
    canonical_parts = [p for p in CANONICAL_CHAPTER_DIRS if (base / p).is_dir()]
    legacy_dir = (base / "translation").is_dir()
    legacy_final = (base / "final").is_dir()
    legacy = legacy_dir or legacy_final
    canonical_sources = has_canonical_sources(base)
    if not canonical_parts and not legacy:
        return "empty"
    if legacy and canonical_sources:
        return "mixed"
    if legacy and not canonical_sources:
        return "legacy"
    return "canonical"


def chapter_statuses(
    chapter_dir: str | Path | None,
    *,
    in_translation: bool | None = None,
    translated: bool | None = None,
    cleaned: bool | None = None,
    upscaled: bool | None = None,
) -> dict[str, bool]:
    """Независимые статусы главы (наличие исходников и выполненных операций).

    * ``source_received`` — исходники получены (есть файлы в raw или legacy);
    * ``cleaned`` — выполнялось удаление водяных знаков;
    * ``upscaled`` — выполнялся апскейл;
    * ``in_translation`` — глава добавлена в перевод (связь с переводчиком);
    * ``translated`` — перевод готов (все страницы запечены / отметка трекера).
    """
    if chapter_dir is None:
        return {
            "source_received": False,
            "cleaned": bool(cleaned),
            "upscaled": bool(upscaled),
            "in_translation": bool(in_translation),
            "translated": bool(translated),
        }
    base = Path(chapter_dir)
    source_received = has_any_sources(base)
    ops = read_operations(base)
    if cleaned is None:
        cleaned = bool(ops.get("retouch")) or has_images(base / "retouch")
    if upscaled is None:
        upscaled = bool(ops.get("upscale")) or has_images(base / "upscale")
    if in_translation is None:
        in_translation = bool(
            chapter_clean_dir(base).is_dir() or chapter_translated_dir(base).is_dir()
        )
    if translated is None:
        translated_dir = chapter_translated_dir(base)
        translated_files = list_images(translated_dir)
        translated = bool(translated_files)
    return {
        "source_received": bool(source_received),
        "cleaned": bool(cleaned),
        "upscaled": bool(upscaled),
        "in_translation": bool(in_translation),
        "translated": bool(translated),
    }


def page_clean_dir(file_path: str | Path) -> Path:
    """Папка clean/ для страницы перевода (по файлу-источнику)."""
    root = find_chapter_root(file_path)
    if root is not None:
        return chapter_clean_dir(root)
    return Path(file_path).parent / "clean"


def page_translated_dir(file_path: str | Path) -> Path:
    """Папка translated/ для страницы перевода (по файлу-источнику)."""
    root = find_chapter_root(file_path)
    if root is not None:
        return chapter_translated_dir(root)
    return Path(file_path).parent / "translated"


def page_translation_dir(file_path: str | Path) -> Path:
    root = find_chapter_root(file_path)
    if root is not None:
        return chapter_translation_dir(root)
    return Path(file_path).parent


def page_clean_path(file_path: str | Path) -> Path:
    source = Path(file_path)
    return page_clean_dir(file_path) / f"{source.stem}.png"


def page_translated_path(file_path: str | Path, export_format: str = "png") -> Path:
    source = Path(file_path)
    return page_translated_dir(file_path) / f"{source.stem}.{export_format}"


def chapter_summary_stage_presence(chapter_dir: str | Path) -> dict[str, bool]:
    """Наличие этапов для sidecar/API.

    ``retouch``/``upscale`` — это флаги выполненных операций над raw, а не папки.
    ``final`` оставлен только для чтения legacy.
    """
    base = Path(chapter_dir)
    ops = read_operations(base)
    return {
        "raw": has_any_sources(base),
        "retouch": bool(ops.get("retouch")) or has_images(base / "retouch"),
        "upscale": bool(ops.get("upscale")) or has_images(base / "upscale"),
        "translation_clean": chapter_clean_dir(base).is_dir(),
        "translation_translated": chapter_translated_dir(base).is_dir(),
        "final": has_images(base / "final"),
    }


def file_version_token(path: str | Path | None) -> str | None:
    """Версия файла для cache-busting URL: mtime + размер. ``None`` если файла нет."""
    if not path:
        return None
    try:
        st = os.stat(str(path))
    except OSError:
        return None
    mtime_ns = getattr(st, "st_mtime_ns", int(st.st_mtime * 1_000_000_000))
    return f"{mtime_ns}-{st.st_size}"


def file_fingerprint(folder: str | Path) -> str | None:
    base = Path(folder)
    if not base.is_dir():
        return None
    digest = hashlib.sha256()
    found = False
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames.sort()
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            fp = Path(dirpath) / name
            try:
                st = fp.stat()
            except OSError:
                continue
            found = True
            digest.update(
                f"{fp.relative_to(base)}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "surrogateescape")
            )
    return digest.hexdigest() if found else None


def is_stitchable_folder(path: str | Path) -> bool:
    """Можно ли склеивать страницы в этой папке (рабочий комплект этапа)."""
    folder = Path(path)
    root = find_chapter_root(folder)
    if root is None:
        return False
    if folder == root:
        return False
    try:
        folder.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    if "clean" in [p.casefold() for p in folder.relative_to(root).parts]:
        # клин — тоже рабочий этап перевода
        pass
    return True


__all__ = [
    "CANONICAL_CHAPTER_DIRS",
    "CANONICAL_SOURCE_STAGES",
    "IMAGE_EXTENSIONS",
    "KNOWN_STAGE_DIRS",
    "LEGACY_CHAPTER_DIRS",
    "LEGACY_SOURCE_STAGES",
    "TRANSLATION_SOURCE_PRIORITY",
    "TRANSLATION_SUBDIRS",
    "chapter_clean_dir",
    "chapter_layout",
    "chapter_source_pages",
    "chapter_statuses",
    "chapter_summary_stage_presence",
    "chapter_translated_dir",
    "chapter_translation_dir",
    "clean_path_matches_source",
    "file_fingerprint",
    "file_version_token",
    "find_chapter_root",
    "has_any_sources",
    "has_canonical_sources",
    "has_images",
    "image_area",
    "image_dimensions",
    "is_legacy_layout",
    "is_stitchable_folder",
    "legacy_translation_root_pages",
    "list_images",
    "natural_key",
    "page_clean_dir",
    "page_clean_path",
    "page_translated_dir",
    "page_translated_path",
    "page_translation_dir",
    "read_operations",
    "resolve_translation_subdir",
]
