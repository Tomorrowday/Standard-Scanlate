"""Единый библиотечный слой Standard Scanlate.

Единая библиотека артефактов на HDD::

    <library_root>/
      .tmp/                 # временные файлы задач (чистятся при старте/вручную)
      .trash/               # корзина библиотеки (настройка «сначала в корзину»)
      series/
        <series_dir>/
          series.json
          chapters/
            <chapter_dir>/
              chapter.json
              raw/ clean/ translated/ (+ legacy retouch/ upscale/ final/)

Здесь живёт единственная реализация работы с библиотекой: разрешение путей,
создание папок/боковых файлов, инвентаризация этапов и учёт размеров, удаление
этапов, корзина, `.tmp`, кэш миниатюр, поиск
и очистка мусора, проверка путей и перепривязка корня. Источник истины по
метаданным — единая `data/scanlate.db`; физическое наличие этапа определяется
по папке.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from scanlate.tracker.config import Config
from scanlate.tracker.errors import AppError, NotFoundError
from scanlate.tracker.models import AppSetting, Chapter, ChapterLink, Series, StageState, utcnow

from . import paths as structure
from .trash import (
    move_to_trash,
    trash_overview,
    trash_root,
)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif", ".bmp", ".tif", ".tiff"}
TEXT_EXTENSIONS = {".json", ".txt"}
ALLOWED_LIBRARY_EXTENSIONS = IMAGE_EXTENSIONS | TEXT_EXTENSIONS

# Канонические этапы. ``final`` оставлен для чтения/удаления старых проектов:
# в новой модели развороты — это заменённые страницы рабочего комплекта.
STAGES = ("raw", "retouch", "upscale", "final")
STAGE_ORDER = ("raw", "retouch", "upscale", "final")
CANONICAL_STAGES = ("raw", "retouch", "upscale")
TRACKER_MUTABLE_STAGES = ("raw", "retouch", "upscale", "final")
TRANSLATION_SUBSTAGES = ("translation_clean", "translation_translated")
ALL_STAGE_KEYS = ("raw", "retouch", "upscale", "translation_clean", "translation_translated", "final")

STAGE_LABELS = {
    "raw": "Исходные страницы (raw)",
    "retouch": "Ретушь (удаление водяных знаков)",
    "upscale": "Апскейл (MangaJaNai 2× PNG)",
    "clean": "Клин текста (clean)",
    "translation_clean": "Клин текста (clean)",
    "translated": "Запечённые страницы (translated)",
    "translation_translated": "Запечённые страницы (translated)",
    "translation": "Проект перевода (translation, legacy)",
    "final": "Готовые развороты (final, legacy)",
}

FORBIDDEN_CHARS = set('<>:"/\\|?*')
RESERVED_WINDOWS = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


# --------------------------------------------------------------------------- #
# Базовые утилиты путей
# --------------------------------------------------------------------------- #

class LibraryError(AppError):
    """Ошибка библиотечного слоя (обычно 400)."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_uid() -> str:
    return str(uuid.uuid4())


def _norm_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def is_within(path: str | Path, root: str | Path) -> bool:
    try:
        p = _norm_key(Path(path).resolve(strict=False) if not _long_path_needed(path) else path)
        r = _norm_key(Path(root).resolve(strict=False) if not _long_path_needed(root) else root)
    except OSError:
        p = _norm_key(path)
        r = _norm_key(root)
    if p == r:
        return True
    return p.startswith(r.rstrip("\\/") + os.sep) or p.startswith(r.rstrip("\\/") + "/")


def _long_path_needed(path: str | Path) -> bool:
    return len(str(path)) >= 250


def _fs(path: str | Path) -> str:
    """Windows long-path helper for filesystem calls."""
    text = str(path)
    if os.name == "nt" and len(text) >= 240 and not text.startswith("\\\\?\\"):
        if text.startswith("\\\\"):
            return "\\\\?\\UNC\\" + text[2:]
        return "\\\\?\\" + os.path.abspath(text)
    return text


def ensure_within_root(path: str | Path, root: str | Path) -> Path:
    root_path = Path(root).expanduser().resolve(strict=False)
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root_path / candidate
    candidate = candidate.resolve(strict=False)
    if not is_within(candidate, root_path):
        raise LibraryError(f"Путь выходит за пределы библиотеки {root_path}: {path}")
    return candidate


def _root_from_value(config: Config, value: str | Path) -> Path:
    path = Path(str(value)).expanduser()
    if not path.is_absolute():
        path = config.base_dir / path
    return path.resolve()


def effective_library_root(config: Config, settings: dict[str, Any] | None = None) -> Path:
    """Корень библиотеки: env MANGA_LIBRARY_ROOT > settings.library_root > Config."""
    env = os.environ.get("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        return _root_from_value(config, env.strip())
    if settings:
        value = settings.get("library_root")
        if value:
            return _root_from_value(config, value)
    return Path(config.library_root).expanduser().resolve()


def resolve_library_root(session: Session | None, config: Config) -> Path:
    env = os.environ.get("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        return _root_from_value(config, env.strip())
    if session is not None:
        row = session.get(AppSetting, "library_root")
        if row is not None and row.value and row.value.strip():
            return _root_from_value(config, row.value.strip())
    return Path(config.library_root).expanduser().resolve()


def resolve_library_root_from_db(
    db_path: str | Path | None,
    fallback: str | Path,
    *,
    base_dir: str | Path | None = None,
) -> Path:
    """Единое разрешение корня для модулей без ORM-сессии (переводчик, скрипты).

    Приоритет тот же, что у трекера: env MANGA_LIBRARY_ROOT > settings.library_root
    в единой БД > fallback. Это гарантирует, что после перепривязки корня или
    смены настройки все части приложения видят один и тот же путь.
    """
    env = os.environ.get("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        env_path = Path(env.strip()).expanduser()
        if not env_path.is_absolute():
            env_path = Path(base_dir or Path.cwd()) / env_path
        return env_path.resolve()
    fallback_path = Path(fallback).expanduser().resolve()
    if db_path is not None:
        db_file = Path(db_path)
        if db_file.is_file():
            try:
                con = sqlite3.connect(str(db_file), timeout=2.0)
                try:
                    row = con.execute(
                        "SELECT value FROM settings WHERE key = 'library_root'"
                    ).fetchone()
                finally:
                    con.close()
                if row and row[0] and str(row[0]).strip():
                    stored = Path(str(row[0]).strip()).expanduser()
                    if not stored.is_absolute():
                        stored = Path(base_dir or fallback_path.parent) / stored
                    return stored.resolve()
            except sqlite3.Error:
                pass
    return fallback_path


def ensure_in_library(path: str | Path, root: str | Path) -> Path:
    """Совместимый алиас единой проверки пути внутри корня библиотеки."""
    return ensure_within_root(path, root)


def library_root_dir(root: str | Path) -> Path:
    path = Path(root).expanduser().resolve(strict=False)
    path.mkdir(parents=True, exist_ok=True)
    return path


def series_root(root: str | Path) -> Path:
    return Path(root).expanduser().resolve(strict=False) / "series"


def tmp_root(root: str | Path) -> Path:
    return Path(root).expanduser().resolve(strict=False) / ".tmp"


def ensure_tmp_dir(root: str | Path) -> Path:
    base = library_root_dir(root)
    path = base / ".tmp"
    path.mkdir(parents=True, exist_ok=True)
    return ensure_within_root(path, base)


def stage_dir_name(stage: str) -> str:
    mapping = {
        "raw": "raw",
        "retouch": "retouch",
        "upscale": "upscale",
        "translation": "translation",  # только для удаления legacy-папки
        "clean": "clean",
        "translation_clean": "clean",
        "translated": "translated",
        "translation_translated": "translated",
        "final": "final",
    }
    if stage not in mapping:
        raise LibraryError(f"Неизвестный этап: {stage}")
    return mapping[stage]


def stage_dir(chapter_dir: str | Path, stage: str, root: str | Path | None = None) -> Path:
    """Папка этапа главы (единый сервис путей canonical/legacy)."""
    base = Path(chapter_dir)
    if stage in ("clean", "translation_clean"):
        path = structure.chapter_clean_dir(base)
    elif stage in ("translated", "translation_translated"):
        path = structure.chapter_translated_dir(base)
    else:
        path = base / stage_dir_name(stage)
    if root is not None:
        path = ensure_within_root(path, root)
    return path


# --------------------------------------------------------------------------- #
# Имена папок / sidecar
# --------------------------------------------------------------------------- #

def sanitize_name(text: str, max_len: int = 90) -> str:
    s = str(text or "")
    s = "".join(" " if (ord(ch) < 32 or ch in FORBIDDEN_CHARS) else ch for ch in s)
    s = re.sub(r"\s+", " ", s).strip().rstrip(" .")
    if not s:
        s = "Без названия"
    if s.upper() in RESERVED_WINDOWS:
        s = s + "_"
    if len(s) > max_len:
        s = s[:max_len].rstrip(" .")
    return s


def decimal_str(value: Any) -> str | None:
    if value is None:
        return None
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if d == 0:
        return "0"
    return format(d.normalize(), "f")


def parse_chapter_number(raw: Any) -> float | None:
    """Достаёт номер главы из '1', 'ch 1', '第３話', '6.5' и подобных строк."""
    if raw is None:
        return None
    text = str(raw)
    # Сначала общий парсер трекера: он понимает части «第27話-2», «第4話②»
    # и дробные номера, чтобы папки/переводчик совпадали с реальным номером.
    try:
        from scanlate.tracker.parsing import parse_chapter_number as _tracker_parse

        parsed = _tracker_parse(text)
        if parsed is not None:
            return parsed
    except Exception:
        pass
    normalized = unicodedata.normalize("NFKC", text)
    match = re.search(r"(\d+)(?:[._,](\d+))?", normalized)
    if not match:
        return None
    whole = int(match.group(1))
    frac = match.group(2)
    if frac:
        try:
            return float(f"{whole}.{frac}")
        except ValueError:
            return float(whole)
    return float(whole)


def number_meta(chapter_number: Any) -> dict[str, Any]:
    number = parse_chapter_number(chapter_number)
    if number is None:
        return {
            "number": None,
            "kind": "special",
            "label": str(chapter_number or "").strip() or "Спецглава",
        }
    value: int | float = int(number) if number.is_integer() else number
    return {"number": value, "kind": "regular", "label": str(value)}


def _format_chapter_dir_name(value: Any) -> str | None:
    ds = decimal_str(value)
    if ds is None:
        return None
    if "." in ds:
        int_part, frac = ds.split(".", 1)
        try:
            int_fmt = f"{int(int_part):03d}"
        except ValueError:
            int_fmt = int_part
        return sanitize_name(f"Глава {int_fmt}.{frac}")
    try:
        return sanitize_name(f"Глава {int(Decimal(ds)):03d}")
    except (ValueError, InvalidOperation):
        return sanitize_name(f"Глава {ds}")


def readable_chapter_name(
    number: Any = None,
    kind: str | None = None,
    label: str | None = None,
    fallback: str | None = None,
) -> str:
    """Человекочитаемое имя папки главы.

    Поддерживает оба исторических вызова:
      * трекер: ``readable_chapter_name(chapter.number, chapter.kind, chapter.label)``;
      * переводчик: ``readable_chapter_name("Chapter 1")`` / ``readable_chapter_name(raw, fallback)``.
    """
    suffix_source: Any = None
    if number is not None:
        formatted = _format_chapter_dir_name(number)
        if formatted is None:
            parsed = parse_chapter_number(number)
            if parsed is not None:
                formatted = _format_chapter_dir_name(parsed)
        if formatted is not None:
            return formatted
        suffix_source = number
    elif kind is None and label is not None:
        # Вызов в стиле переводчика: единственный аргумент — номер/название главы строкой.
        parsed = parse_chapter_number(label)
        if parsed is not None:
            formatted = _format_chapter_dir_name(parsed)
            if formatted is not None:
                return formatted
        suffix_source = label
    else:
        suffix_source = label or fallback
    suffix = sanitize_name(suffix_source or fallback or "", max_len=70)
    if suffix and suffix != "Без названия":
        return sanitize_name(f"Спецглава — {suffix}", max_len=90)
    return "Спецглава"


def unique_dir_name(parent: Path, proposed: str, used: set[str] | None = None) -> str:
    return _unique_dir_name(parent, proposed, used)


def read_json(path: str | Path, default: Any = None) -> Any:
    try:
        with open(_fs(path), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def write_json_atomic(path: str | Path, data: Any, tmp_dir: str | Path | None = None) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if tmp_dir is not None:
        tdir = Path(tmp_dir)
        tdir.mkdir(parents=True, exist_ok=True)
        tmp = tdir / f".json-{os.getpid()}-{uuid.uuid4().hex[:10]}.tmp"
        try:
            with open(_fs(tmp), "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=2)
            os.replace(_fs(tmp), _fs(target))
            return
        except OSError:
            try:
                os.unlink(_fs(tmp))
            except OSError:
                pass
    tmp = target.with_name(f".{target.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp")
    with open(_fs(tmp), "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(_fs(tmp), _fs(target))


def tree_stats(path: str | Path) -> dict[str, Any]:
    """Количество файлов и байт в папке (рекурсивно, без перехода по ссылкам)."""
    base = Path(path)
    files = 0
    size = 0
    if not base.exists():
        return {"exists": False, "files": 0, "bytes": 0}
    if base.is_file():
        try:
            return {"exists": True, "files": 1, "bytes": base.stat().st_size}
        except OSError:
            return {"exists": True, "files": 1, "bytes": 0}
    for dirpath, dirnames, filenames in os.walk(_fs(base)):
        dirnames[:] = [d for d in dirnames if not os.path.islink(os.path.join(dirpath, d))]
        real_dir = dirpath
        if real_dir.startswith("\\\\?\\"):
            real_dir = real_dir[4:]
        for name in filenames:
            fp = os.path.join(real_dir, name)
            try:
                size += os.path.getsize(_fs(fp))
                files += 1
            except OSError:
                files += 1
    return {"exists": True, "files": files, "bytes": size}


def thumb_cache_pid(chapter_uid: str) -> str:
    """ID папки кэша миниатюр для главы (совпадает с ProjectStore._pid)."""
    return hashlib.sha1(f"library:{chapter_uid}".encode("utf-8")).hexdigest()[:12]


def disk_usage(path: str | Path) -> dict[str, int] | None:
    """Свободное место на томе, где лежит путь (или его ближайший существующий родитель)."""
    probe = Path(path).expanduser()
    try:
        while not probe.exists() and probe.parent != probe:
            probe = probe.parent
        usage = shutil.disk_usage(_fs(probe))
    except OSError:
        return None
    return {
        "total_bytes": int(usage.total),
        "used_bytes": int(usage.used),
        "free_bytes": int(usage.free),
    }


def stage_stats(chapter_dir: str | Path, stage: str) -> dict[str, Any]:
    base = Path(chapter_dir)
    if stage in ("retouch", "upscale"):
        # В новой модели это операции над raw, а не папки. Для старых глав
        # ещё может существовать отдельная папка — читаем её как fallback.
        legacy_path = base / stage
        legacy_stats = tree_stats(legacy_path)
        if legacy_stats["exists"] and legacy_stats["files"] > 0:
            return {
                "stage": stage,
                "path": str(legacy_path),
                "exists": True,
                "present": True,
                "files": legacy_stats["files"],
                "bytes": legacy_stats["bytes"],
                "applied": True,
                "legacy": True,
            }
        applied = bool(structure.read_operations(base).get(stage))
        return {
            "stage": stage,
            "path": str(base / "raw"),
            "exists": applied,
            "present": applied,
            "files": 0,
            "bytes": 0,
            "applied": applied,
        }
    path = stage_dir(chapter_dir, stage)
    stats = tree_stats(path)
    present = bool(stats["exists"])
    if stage in ("raw", "final"):
        # Пустая папка этапа считается отсутствующей (кроме translation,
        # где пустая папка проекта переводчика — допустимое состояние).
        present = bool(stats["exists"] and stats["files"] > 0)
    return {
        "stage": stage,
        "path": str(path),
        "exists": bool(stats["exists"]),
        "present": present,
        "files": stats["files"],
        "bytes": stats["bytes"],
    }


def chapter_stages_summary(chapter_dir: str | Path) -> dict[str, dict[str, Any]]:
    return {stage: stage_stats(chapter_dir, stage) for stage in STAGES}


def translation_summary(chapter_dir: str | Path) -> dict[str, Any]:
    base = Path(chapter_dir)
    clean = structure.chapter_clean_dir(base)
    translated = structure.chapter_translated_dir(base)
    summary = {
        "input_pages": 0,
        "legacy_input_pages": 0,
        "clean": False,
        "clean_files": 0,
        "clean_bytes": 0,
        "translated": False,
        "translated_files": 0,
        "translated_bytes": 0,
        "json_files": 0,
        "clean_path": str(clean),
        "translated_path": str(translated),
        "layout": structure.chapter_layout(base),
    }
    # Входные страницы в legacy translation/ — только признак старой раскладки.
    legacy_inputs = structure.legacy_translation_root_pages(base)
    summary["input_pages"] = len(legacy_inputs)
    summary["legacy_input_pages"] = len(legacy_inputs)
    # JSON-скрипты диалогов теперь хранятся в корне главы.
    try:
        for child in list(base.iterdir()):
            if (
                child.is_file()
                and not child.name.startswith(".")
                and child.suffix.lower() == ".json"
                and child.name.lower() not in ("chapter.json", "review.json")
            ):
                summary["json_files"] += 1
    except OSError:
        pass
    for key, folder in (("clean", clean), ("translated", translated)):
        stats = tree_stats(folder)
        summary[f"{key}_files"] = stats["files"]
        summary[f"{key}_bytes"] = stats["bytes"]
        summary[key] = bool(stats["files"] > 0 or stats["exists"])
    return summary


def _file_fingerprint(folder: Path) -> str | None:
    if not folder.is_dir():
        return None
    digest = hashlib.sha256()
    found = False
    for dirpath, dirnames, filenames in os.walk(_fs(folder)):
        dirnames.sort()
        if dirpath.startswith("\\\\?\\"):
            dirpath = dirpath[4:]
        for name in sorted(filenames):
            fp = os.path.join(dirpath, name)
            try:
                st = os.stat(_fs(fp))
            except OSError:
                continue
            found = True
            digest.update(f"{os.path.relpath(fp, folder)}|{st.st_size}|{st.st_mtime_ns}\n".encode("utf-8", "surrogateescape"))
    return digest.hexdigest() if found else None


@dataclass
class LibraryIndex:
    root: Path
    series_by_uid: dict[str, Path] = field(default_factory=dict)
    chapters_by_uid: dict[str, Path] = field(default_factory=dict)
    chapter_series_uid: dict[str, str | None] = field(default_factory=dict)
    series_sidecars: dict[str, dict[str, Any]] = field(default_factory=dict)
    chapter_sidecars: dict[str, dict[str, Any]] = field(default_factory=dict)
    series_dirs: list[Path] = field(default_factory=list)
    chapter_dirs: list[tuple[Path, Path]] = field(default_factory=list)


def scan_library(root: str | Path) -> LibraryIndex:
    root_path = Path(root).expanduser().resolve(strict=False)
    index = LibraryIndex(root=root_path)
    sroot = root_path / "series"
    if not sroot.is_dir():
        return index
    try:
        series_dirs = sorted((p for p in sroot.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
    except OSError:
        return index
    for sdir in series_dirs:
        index.series_dirs.append(sdir)
        sidecar = read_json(sdir / "series.json")
        if isinstance(sidecar, dict) and sidecar.get("uid"):
            uid = str(sidecar["uid"])
            index.series_by_uid[uid] = sdir
            index.series_sidecars[uid] = sidecar
        chapters_dir = sdir / "chapters"
        if not chapters_dir.is_dir():
            continue
        try:
            cdirs = sorted((p for p in chapters_dir.iterdir() if p.is_dir()), key=lambda p: p.name.casefold())
        except OSError:
            continue
        series_uid = str(sidecar.get("uid")) if isinstance(sidecar, dict) and sidecar.get("uid") else None
        for cdir in cdirs:
            index.chapter_dirs.append((sdir, cdir))
            csidecar = read_json(cdir / "chapter.json")
            if isinstance(csidecar, dict) and csidecar.get("uid"):
                cuid = str(csidecar["uid"])
                index.chapters_by_uid[cuid] = cdir
                index.chapter_sidecars[cuid] = csidecar
                index.chapter_series_uid[cuid] = str(csidecar.get("series_uid") or series_uid or "") or None
    return index


def _unique_dir_name(parent: Path, proposed: str, used: set[str] | None = None) -> str:
    used = used if used is not None else set()
    name = sanitize_name(proposed)
    base = name
    counter = 2
    while True:
        key = name.casefold()
        exists = False
        try:
            exists = any(p.name.casefold() == key for p in parent.iterdir()) if parent.is_dir() else False
        except OSError:
            exists = False
        if key not in used and not exists:
            used.add(key)
            return name
        name = sanitize_name(f"{base} ({counter})")
        counter += 1


def _series_proposed_name(series: Series) -> str:
    return (series.title_ru or "").strip() or (series.title_original or "").strip() or f"Серия {series.id}"


_DIR_SUFFIX_RE = re.compile(r"\s*\(\d+\)$")


def _prefer_series_candidate(candidates: list[Path], root: Path) -> Path | None:
    """Выбирает основную папку тайтла, а не старый дубль «Имя (2)»."""
    if not candidates:
        return None
    unique: dict[str, Path] = {}
    for candidate in candidates:
        unique.setdefault(_norm_key(candidate), candidate)
    root_key = _norm_key(root)

    def sort_key(path: Path) -> tuple[int, int, str]:
        try:
            rel = _norm_key(path)
        except OSError:
            rel = str(path)
        return (
            1 if _DIR_SUFFIX_RE.search(path.name) else 0,
            len(path.name),
            rel if rel.startswith(root_key) else path.name.casefold(),
        )

    return min(unique.values(), key=sort_key)


def _resolve_series_dir(
    root: Path,
    index: LibraryIndex,
    series: Series,
    *,
    create: bool = False,
    used_names: set[str] | None = None,
    session: Session | None = None,
    chapter: Chapter | None = None,
) -> Path:
    sroot = root / "series"
    uid = str(series.uid) if series.uid else None
    proposed = sanitize_name(_series_proposed_name(series))
    proposed_key = proposed.casefold()

    # 1. Папка, уже привязанная к переводческому тайтлу этой же серии.
    if session is not None:
        try:
            from scanlate.translator.models import TranslatorTitle

            title = session.scalar(
                select(TranslatorTitle).where(TranslatorTitle.canonical_series_id == series.id)
            )
            if title is not None and title.folder_path:
                folder = Path(title.folder_path).expanduser()
                if not folder.is_absolute():
                    folder = root / folder
                folder = folder.resolve(strict=False)
                if folder.is_dir() and folder.parent == sroot:
                    side = read_json(folder / "series.json")
                    side_tracker = side.get("tracker_series_id") if isinstance(side, dict) else None
                    if side_tracker is None or str(side_tracker) == str(series.id):
                        return folder
        except Exception:
            pass

    # 2. Прямая папка главы из raw_path (самый надёжный признак).
    if chapter is not None and chapter.raw_path:
        try:
            raw_path = ensure_within_root(chapter.raw_path, root)
            rel = raw_path.resolve(strict=False).relative_to(sroot.resolve(strict=False))
            if len(rel.parts) >= 3 and rel.parts[1].casefold() == "chapters":
                candidate = sroot / rel.parts[0]
                if candidate.is_dir():
                    return candidate
        except (LibraryError, ValueError, OSError):
            pass

    # 3. Поиск по sidecar серии/глав. UID — основной ключ, tracker_series_id —
    #    страховка для старых/восстановленных папок без UID в series.json.
    uid_matches: list[Path] = []
    tracker_matches: list[Path] = []
    name_matches: list[Path] = []
    chapter_matches: list[Path] = []
    live_other_uid: bool | None = None
    for sdir in index.series_dirs:
        if not sdir.is_dir():
            continue
        side = read_json(sdir / "series.json")
        side_dict = side if isinstance(side, dict) else {}
        side_uid = str(side_dict.get("uid")) if side_dict.get("uid") else None
        side_tracker = side_dict.get("tracker_series_id")
        if uid and side_uid == uid:
            uid_matches.append(sdir)
            continue
        if side_tracker is not None and str(side_tracker) == str(series.id):
            tracker_matches.append(sdir)
            continue
        side_name_keys = {
            sdir.name.casefold(),
            str(side_dict.get("slug") or "").strip().casefold(),
            str(side_dict.get("name") or "").strip().casefold(),
        }
        side_name_keys.discard("")
        if proposed_key in side_name_keys:
            adoptable = False
            if side_tracker is None:
                if not side_uid or side_uid == uid:
                    adoptable = True
                elif session is not None:
                    if live_other_uid is None:
                        live_other_uid = (
                            session.scalar(select(Series.id).where(Series.uid == side_uid))
                            is not None
                        )
                    # UID из sidecar больше не принадлежит живой серии — это
                    # осиротевшая/старая папка того же тайтла, её можно вылечить.
                    adoptable = not live_other_uid
            if adoptable:
                name_matches.append(sdir)

    if index.chapter_dirs:
        for sdir, cdir in index.chapter_dirs:
            side = read_json(cdir / "chapter.json")
            if not isinstance(side, dict):
                continue
            side_series_uid = str(side.get("series_uid")) if side.get("series_uid") else None
            side_tracker = side.get("tracker_series_id")
            if (uid and side_series_uid == uid) or (
                side_tracker is not None and str(side_tracker) == str(series.id)
            ):
                chapter_matches.append(sdir)

    candidate = _prefer_series_candidate(
        uid_matches + tracker_matches + chapter_matches + name_matches,
        root,
    )
    if candidate is not None:
        return candidate

    name = _unique_dir_name(sroot, proposed, used_names)
    return sroot / name


def _sidecar_live_chapter_id(session: Session, sidecar: dict[str, Any]) -> int | None:
    """ID существующей главы БД, которой принадлежит sidecar папки (или None)."""
    side_uid = sidecar.get("uid")
    if side_uid:
        owner = session.scalar(select(Chapter.id).where(Chapter.uid == str(side_uid)))
        if owner is not None:
            return int(owner)
    tracker_id = sidecar.get("tracker_chapter_id")
    if tracker_id is not None:
        try:
            if session.get(Chapter, int(tracker_id)) is not None:
                return int(tracker_id)
        except (TypeError, ValueError):
            pass
    return None


def _adopt_chapter_dir_identity(
    session: Session,
    root: Path,
    chapter: Chapter,
    chapter_dir: Path,
) -> bool:
    """Привязывает пересозданную главу к папке удалённой главы с тем же UID.

    После удаления главы из БД её папка с ``chapter.json`` остаётся в
    библиотеке. Когда мониторинг создаёт главу заново, у неё новый UID и
    случайный id, поэтому без этой привязки папка считается чужой/сиротой и
    скачивание создаёт дубль «Глава 001 (2)». Сохраняем UID из sidecar, чтобы
    вместе с ним продолжили работать stage_states и проекты чистки.
    """
    sidecar = read_json(chapter_dir / "chapter.json")
    if not isinstance(sidecar, dict):
        return False
    side_uid = sidecar.get("uid")
    if not side_uid:
        return False
    side_uid = str(side_uid)
    if chapter.uid == side_uid:
        return False
    conflict = session.scalar(
        select(Chapter).where(Chapter.uid == side_uid, Chapter.id != chapter.id)
    )
    if conflict is not None:
        return False
    old_uid = chapter.uid
    chapter.uid = side_uid
    for link in session.scalars(
        select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
    ).all():
        link.chapter_uid = side_uid
    updated = dict(sidecar)
    updated["tracker_chapter_id"] = chapter.id
    updated["tracker_series_id"] = chapter.series_id
    updated["uid"] = side_uid
    write_json_atomic(chapter_dir / "chapter.json", updated, tmp_dir=ensure_tmp_dir(root))
    if old_uid and old_uid != side_uid:
        # У новой главы до привязки не могло быть настоящих артефактов, но
        # перенесём случайно созданные строки stage_states на сохранённый UID.
        for row in session.scalars(
            select(StageState).where(StageState.chapter_uid == old_uid)
        ).all():
            if session.get(StageState, (side_uid, row.stage)) is None:
                row.chapter_uid = side_uid
    return True


def _find_matching_chapter_dir(
    root: Path,
    index: LibraryIndex,
    series: Series,
    chapter: Chapter,
    series_dir: Path,
    session: Session | None = None,
) -> Path | None:
    """Ищет уже существующую папку главы по номеру/метке в папке тайтла."""
    chapters_dir = series_dir / "chapters"
    if not chapters_dir.is_dir():
        return None
    try:
        dirs = sorted(
            (p for p in chapters_dir.iterdir() if p.is_dir()),
            key=lambda p: p.name.casefold(),
        )
    except OSError:
        return None
    proposed = readable_chapter_name(chapter.number, chapter.kind, chapter.label)
    proposed_key = proposed.casefold()
    suffix_re = re.compile(r"\s*\(\d+\)$")
    candidates: list[tuple[int, int, str, Path]] = []
    for cdir in dirs:
        side = read_json(cdir / "chapter.json")
        sidecar = side if isinstance(side, dict) else {}
        if session is not None:
            owner = _sidecar_live_chapter_id(session, sidecar)
            if owner is not None and owner != chapter.id:
                continue
        else:
            side_uid = sidecar.get("uid")
            if side_uid and str(side_uid) != (chapter.uid or ""):
                continue
        name_key = cdir.name.casefold()
        base_key = suffix_re.sub("", cdir.name).casefold()
        score: int | None = None
        if name_key == proposed_key:
            score = 100
        elif base_key == proposed_key:
            score = 80
        if sidecar:
            side_kind = str(sidecar.get("kind") or "regular")
            if chapter.number is not None:
                side_num = parse_chapter_number(sidecar.get("number"))
                if (
                    side_num is not None
                    and abs(side_num - float(chapter.number)) < 1e-6
                    and side_kind == chapter.kind
                ):
                    score = max(score or 0, 90)
            elif chapter.kind == "special" and side_kind == "special":
                side_label = str(sidecar.get("label") or "").strip()
                if side_label and side_label == (chapter.label or "").strip():
                    score = max(score or 0, 85)
        if score is None:
            continue
        has_content = False
        try:
            has_content = bool(structure.chapter_source_pages(cdir)[2]) or any(
                structure.has_images(cdir / stage_name)
                for stage_name in ("raw", "retouch", "upscale", "translation")
            )
        except OSError:
            has_content = False
        if has_content:
            score += 5
        if suffix_re.search(cdir.name):
            score -= 1
        candidates.append((score, len(cdir.name), cdir.name.casefold(), cdir))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
    return candidates[0][3]


def _resolve_chapter_dir(
    root: Path,
    index: LibraryIndex,
    series: Series,
    chapter: Chapter,
    series_dir: Path,
    *,
    create: bool = False,
    used_names: set[str] | None = None,
    session: Session | None = None,
) -> Path:
    uid = chapter.uid
    if uid and uid in index.chapters_by_uid:
        return index.chapters_by_uid[uid]
    # Существующий raw_path внутри библиотеки однозначно указывает на главу.
    if chapter.raw_path:
        try:
            rp = ensure_within_root(chapter.raw_path, root)
            if rp.name.lower() == "raw":
                candidate = rp.parent
                if is_within(candidate, root / "series") and candidate.parent.parent == series_dir:
                    if session is not None:
                        _adopt_chapter_dir_identity(session, root, chapter, candidate)
                    return candidate
            elif rp.name.lower() in ("retouch", "upscale", "final"):
                candidate = rp.parent
                if is_within(candidate, root / "series") and candidate.parent.parent == series_dir:
                    if session is not None:
                        _adopt_chapter_dir_identity(session, root, chapter, candidate)
                    return candidate
        except LibraryError:
            pass
    # Папка могла остаться от удалённой главы с тем же номером/меткой.
    matched = _find_matching_chapter_dir(
        root, index, series, chapter, series_dir, session=session
    )
    if matched is not None:
        if session is not None:
            _adopt_chapter_dir_identity(session, root, chapter, matched)
        return matched
    proposed = readable_chapter_name(chapter.number, chapter.kind, chapter.label)
    chapters_dir = series_dir / "chapters"
    name = _unique_dir_name(chapters_dir, proposed, used_names)
    return chapters_dir / name


def _series_sidecar_payload(series: Series, folder_name: str, existing: dict[str, Any] | None = None) -> dict[str, Any]:
    payload = dict(existing or {})
    payload.update(
        {
            "schema_version": 1,
            "uid": series.uid,
            "tracker_series_id": series.id,
            "name": _series_proposed_name(series),
            "title_original": series.title_original,
            "title_ru": series.title_ru,
            "slug": folder_name,
        }
    )
    payload.setdefault("generated_at", now_iso())
    payload["updated_at"] = now_iso()
    return payload


def _sidecar_stages(chapter_dir: Path, ops: dict[str, bool] | None = None) -> dict[str, bool]:
    ops = ops or structure.read_operations(chapter_dir)
    stages = {
        "raw": bool(structure.has_any_sources(chapter_dir)),
        "retouch": bool(ops.get("retouch")),
        "upscale": bool(ops.get("upscale")),
        "translation_clean": bool(structure.has_images(structure.chapter_clean_dir(chapter_dir))),
        "translation_translated": bool(structure.has_images(structure.chapter_translated_dir(chapter_dir))),
        "final": bool(stage_stats(chapter_dir, "final")["present"]),
    }
    return stages


def _chapter_sidecar_payload(
    chapter_dir: Path,
    chapter: Chapter,
    series: Series,
    existing: dict[str, Any] | None = None,
    *,
    operations: dict[str, bool] | None = None,
) -> dict[str, Any]:
    payload = dict(existing or {})
    ops = operations or _sidecar_operations(None, chapter.uid, existing)
    stages = _sidecar_stages(chapter_dir, ops)
    statuses = structure.chapter_statuses(
        chapter_dir,
        in_translation=bool(chapter.downloaded or payload.get("translator_chapter_id")),
        translated=bool(chapter.translated),
        cleaned=bool(ops.get("retouch")),
        upscaled=bool(ops.get("upscale")),
    )
    payload.update(
        {
            "schema_version": 1,
            "uid": chapter.uid,
            "series_uid": series.uid,
            "tracker_series_id": series.id,
            "tracker_chapter_id": chapter.id,
            "number": int(chapter.number) if chapter.number is not None and float(chapter.number).is_integer() else chapter.number,
            "kind": chapter.kind,
            "label": chapter.label,
            "slug": chapter_dir.name,
            "layout": structure.chapter_layout(chapter_dir),
            "stages": stages,
            "operations": ops,
            "statuses": statuses,
            "translation": translation_summary(chapter_dir)
            if (stages.get("translation_clean") or stages.get("translation_translated"))
            else None,
        }
    )
    payload.setdefault("generated_at", now_iso())
    payload["updated_at"] = now_iso()
    return payload


def ensure_series_sidecar(root: Path, series_dir: Path, series: Series) -> dict[str, Any]:
    path = series_dir / "series.json"
    existing = read_json(path)
    payload = _series_sidecar_payload(series, series_dir.name, existing if isinstance(existing, dict) else None)
    if not isinstance(existing, dict) or any(existing.get(k) != payload.get(k) for k in ("uid", "tracker_series_id", "name", "title_original", "title_ru", "slug")):
        write_json_atomic(path, payload, tmp_dir=ensure_tmp_dir(root))
    return payload


def refresh_chapter_sidecar(
    chapter_dir: str | Path,
    *,
    root: str | Path,
    session: Session | None = None,
    chapter: Chapter | None = None,
    series: Series | None = None,
    create: bool = False,
) -> dict[str, Any] | None:
    cdir = Path(chapter_dir)
    path = cdir / "chapter.json"
    existing = read_json(path)
    existing_dict = existing if isinstance(existing, dict) else None
    if chapter is None and session is not None and existing_dict and existing_dict.get("tracker_chapter_id") is not None:
        chapter = session.get(Chapter, int(existing_dict["tracker_chapter_id"]))
    if chapter is not None and series is None:
        if session is not None:
            series = session.get(Series, chapter.series_id)
    if existing_dict is not None:
        if chapter is not None and chapter.uid and existing_dict.get("uid") and existing_dict.get("uid") != chapter.uid:
            raise LibraryError(f"chapter.json принадлежит другой главе: {path}")
        # Обновляем только сводку этапов, сохраняя метаданные миграции.
        probe = dict(existing_dict)
        ops = _sidecar_operations(
            session,
            (chapter.uid if chapter is not None else None) or probe.get("uid"),
            existing_dict,
        )
        stages = _sidecar_stages(cdir, ops)
        probe["stages"] = stages
        probe["operations"] = ops
        probe["layout"] = structure.chapter_layout(cdir)
        probe["statuses"] = structure.chapter_statuses(
            cdir,
            in_translation=bool(probe.get("translator_chapter_id") or (chapter.downloaded if chapter is not None else False)),
            translated=bool(chapter.translated) if chapter is not None else bool(structure.list_images(structure.chapter_translated_dir(cdir))),
            cleaned=bool(ops.get("retouch")),
            upscaled=bool(ops.get("upscale")),
        )
        probe["translation"] = translation_summary(cdir) if (
            stages.get("translation_clean") or stages.get("translation_translated") or stages.get("raw")
        ) else None
        probe["updated_at"] = now_iso()
        if chapter is not None and series is not None:
            probe.update(
                {
                    "uid": chapter.uid or probe.get("uid"),
                    "series_uid": series.uid or probe.get("series_uid"),
                    "tracker_series_id": series.id,
                    "tracker_chapter_id": chapter.id,
                    "number": int(chapter.number) if chapter.number is not None and float(chapter.number).is_integer() else chapter.number,
                    "kind": chapter.kind,
                    "label": chapter.label,
                    "slug": cdir.name,
                }
            )
        if probe != existing_dict:
            write_json_atomic(path, probe, tmp_dir=ensure_tmp_dir(root))
        return probe
    if not create or chapter is None or series is None or not chapter.uid or not series.uid:
        return None
    payload = _chapter_sidecar_payload(
        cdir,
        chapter,
        series,
        operations=_sidecar_operations(session, chapter.uid, existing_dict),
    )
    write_json_atomic(path, payload, tmp_dir=ensure_tmp_dir(root))
    return payload


def chapter_stage_presence(chapter_dir: str | Path) -> dict[str, bool]:
    """Сводка наличия этапов для sidecar (clean/translated на уровне главы)."""
    cdir = Path(chapter_dir)
    return structure.chapter_summary_stage_presence(cdir)


def write_series_sidecar(
    series_dir: Path,
    uid: str,
    name: str,
    translator_title_id: int | None = None,
    root: str | Path | None = None,
    existing: dict[str, Any] | None = None,
    tracker_series_id: int | None = None,
) -> dict[str, Any]:
    """Записать series.json из импорта/сканирования переводчика (единый формат sidecar)."""
    payload = dict(existing or {})
    payload.update(
        {
            "schema_version": 1,
            "uid": uid,
            "name": name,
            "slug": series_dir.name,
        }
    )
    if translator_title_id is not None:
        payload["translator_title_id"] = translator_title_id
    if tracker_series_id is not None:
        payload["tracker_series_id"] = tracker_series_id
    payload.setdefault("generated_at", now_iso())
    payload["updated_at"] = now_iso()
    tmp_dir = ensure_tmp_dir(root) if root is not None else None
    write_json_atomic(series_dir / "series.json", payload, tmp_dir=tmp_dir)
    return payload


def build_chapter_sidecar(
    chapter_dir: Path,
    uid: str,
    series_uid: str | None,
    translator_title_id: int | None,
    translator_chapter_id: int | None,
    chapter_number: Any,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Собрать chapter.json из импорта/сканирования переводчика (единый формат)."""
    payload = dict(existing or {})
    meta = number_meta(chapter_number)
    payload.update(
        {
            "schema_version": 1,
            "uid": uid,
            "series_uid": series_uid or payload.get("series_uid"),
            "number": meta["number"],
            "kind": meta["kind"],
            "label": meta["label"],
            "chapter_number_raw": str(chapter_number),
            "slug": chapter_dir.name,
        }
    )
    if translator_title_id is not None:
        payload["translator_title_id"] = translator_title_id
    if translator_chapter_id is not None:
        payload["translator_chapter_id"] = translator_chapter_id
    payload.setdefault("generated_at", now_iso())
    ops = structure.read_operations(chapter_dir)
    payload["operations"] = ops
    payload["layout"] = structure.chapter_layout(chapter_dir)
    payload["stages"] = chapter_stage_presence(chapter_dir)
    payload["statuses"] = structure.chapter_statuses(
        chapter_dir, cleaned=ops["retouch"], upscaled=ops["upscale"]
    )
    payload["translation"] = translation_summary(chapter_dir) if (
        payload["stages"].get("translation_clean") or payload["stages"].get("translation_translated")
    ) else None
    payload["updated_at"] = now_iso()
    return payload


def refresh_chapter_sidecar_file(
    chapter_dir: str | Path,
    root: str | Path,
) -> dict[str, Any] | None:
    """Обновить сводку этапов в chapter.json, сохраняя остальные поля миграции."""
    cdir = Path(chapter_dir)
    if not cdir.is_dir():
        return None
    path = cdir / "chapter.json"
    existing = read_json(path) if path.is_file() else None
    payload = dict(existing) if isinstance(existing, dict) else {}
    if not payload.get("uid"):
        payload["uid"] = new_uid()
    if not payload.get("series_uid"):
        series_side = read_json(cdir.parent.parent / "series.json")
        if isinstance(series_side, dict) and series_side.get("uid"):
            payload["series_uid"] = series_side["uid"]
    payload.setdefault("schema_version", 1)
    payload["slug"] = cdir.name
    payload.setdefault("label", cdir.name)
    payload.setdefault("kind", "regular")
    payload.setdefault("number", None)
    payload.setdefault("generated_at", now_iso())
    ops = _sidecar_operations(None, payload.get("uid"), payload)
    payload["operations"] = ops
    payload["layout"] = structure.chapter_layout(cdir)
    payload["stages"] = {
        **_sidecar_stages(cdir, ops),
        "retouch": bool(ops["retouch"]),
        "upscale": bool(ops["upscale"]),
    }
    payload["statuses"] = structure.chapter_statuses(
        cdir, cleaned=ops["retouch"], upscaled=ops["upscale"]
    )
    payload["translation"] = translation_summary(cdir) if (
        payload["stages"].get("translation_clean") or payload["stages"].get("translation_translated")
    ) else None
    payload["updated_at"] = now_iso()
    if payload != existing:
        write_json_atomic(path, payload, tmp_dir=ensure_tmp_dir(root))
    return payload


def ensure_uid(session: Session, obj: Series | Chapter) -> str:
    if not obj.uid:
        obj.uid = str(uuid.uuid4())
        session.flush()
    return obj.uid


def ensure_series_dir(
    session: Session,
    root: str | Path,
    series: Series,
    *,
    create: bool = True,
) -> Path:
    root_path = library_root_dir(root)
    ensure_uid(session, series)
    index = scan_library(root_path)
    sdir = _resolve_series_dir(root_path, index, series, create=create, session=session)
    if create:
        sdir.mkdir(parents=True, exist_ok=True)
        ensure_within_root(sdir, root_path)
        ensure_series_sidecar(root_path, sdir, series)
    return sdir


def ensure_chapter_dir(
    session: Session,
    root: str | Path,
    chapter: Chapter,
    *,
    series: Series | None = None,
    create: bool = True,
) -> Path:
    root_path = library_root_dir(root)
    if series is None:
        series = session.get(Series, chapter.series_id)
    if series is None:
        raise NotFoundError("Тайтл главы не найден")
    ensure_uid(session, series)
    index = scan_library(root_path)
    sdir = (
        ensure_series_dir(session, root_path, series, create=create)
        if create
        else _resolve_series_dir(
            root_path, index, series, create=False, session=session, chapter=chapter
        )
    )
    # Пересчитываем индекс после возможного создания папки серии.
    if create:
        index = scan_library(root_path)
        sdir = _resolve_series_dir(
            root_path, index, series, create=False, session=session, chapter=chapter
        )
    # Если глава уже найдена в индексе — используем её.
    if chapter.uid and chapter.uid in index.chapters_by_uid:
        cdir = index.chapters_by_uid[chapter.uid]
    else:
        cdir = _resolve_chapter_dir(
            root_path, index, series, chapter, sdir, create=create, session=session
        )
    ensure_uid(session, chapter)
    if create:
        cdir.mkdir(parents=True, exist_ok=True)
        ensure_within_root(cdir, root_path)
        refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series, create=True)
    return cdir


def planned_chapter_dir(
    session: Session,
    root: str | Path,
    chapter: Chapter,
    *,
    series: Series | None = None,
) -> Path:
    """Путь папки главы без создания на диске (для ленивого создания папок)."""
    root_path = library_root_dir(root)
    if series is None:
        series = session.get(Series, chapter.series_id)
    if series is None:
        raise NotFoundError("Тайтл главы не найден")
    ensure_uid(session, series)
    ensure_uid(session, chapter)
    index = scan_library(root_path)
    existing = chapter_dir_existing(root_path, chapter, index, session=session)
    if existing is not None:
        return existing
    sdir = _resolve_series_dir(
        root_path, index, series, create=False, session=session, chapter=chapter
    )
    return _resolve_chapter_dir(
        root_path, index, series, chapter, sdir, create=False, session=session
    )


def chapter_dir_existing(
    root: str | Path,
    chapter: Chapter,
    index: LibraryIndex | None = None,
    *,
    session: Session | None = None,
) -> Path | None:
    root_path = Path(root).expanduser().resolve(strict=False)
    index = index or scan_library(root_path)
    if chapter.uid and chapter.uid in index.chapters_by_uid:
        return index.chapters_by_uid[chapter.uid]
    if chapter.raw_path:
        try:
            rp = ensure_within_root(chapter.raw_path, root_path)
            for _sdir, cdir in index.chapter_dirs:
                if is_within(rp, cdir):
                    if session is not None:
                        _adopt_chapter_dir_identity(session, root_path, chapter, cdir)
                    return cdir
        except LibraryError:
            pass
    if session is not None:
        series = session.get(Series, chapter.series_id)
        if series is not None:
            sdir = _resolve_series_dir(
                root_path, index, series, create=False, session=session, chapter=chapter
            )
            matched = _find_matching_chapter_dir(
                root_path, index, series, chapter, sdir, session=session
            )
            if matched is not None:
                _adopt_chapter_dir_identity(session, root_path, chapter, matched)
                return matched
    return None


def chapter_dir_for_path(root: str | Path, path: str | Path) -> Path | None:
    """Находит папку главы библиотеки, содержащую указанный путь."""
    root_path = Path(root).expanduser().resolve(strict=False)
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        candidate = root_path / candidate
    candidate = candidate.resolve(strict=False)
    if not is_within(candidate, root_path):
        return None
    # Ищем вверх до chapter.json или структуры series/<s>/chapters/<c>.
    current = candidate if candidate.is_dir() else candidate.parent
    for _ in range(12):
        if current.is_file():
            current = current.parent
        if (current / "chapter.json").is_file():
            return current
        if (
            current.parent.name.casefold() == "chapters"
            and current.parent.parent.parent == root_path / "series"
        ):
            return current
        if current == root_path or current.parent == current:
            break
        current = current.parent
    # Запасной вариант: индекс по sidecar.
    index = scan_library(root_path)
    for _sdir, cdir in index.chapter_dirs:
        if is_within(candidate, cdir):
            return cdir
    return None


# --------------------------------------------------------------------------- #
# Стадии и stage_states
# --------------------------------------------------------------------------- #

def get_stage_state(session: Session, chapter_uid: str, stage: str) -> StageState | None:
    return session.get(StageState, (chapter_uid, stage))


def set_stage_state(
    session: Session,
    chapter_uid: str,
    stage: str,
    state: str,
    *,
    source_fingerprint: str | None = None,
    details: dict[str, Any] | None = None,
) -> StageState:
    row = session.get(StageState, (chapter_uid, stage))
    if row is None:
        row = StageState(chapter_uid=chapter_uid, stage=stage, state=state)
        session.add(row)
    row.state = state
    if source_fingerprint is not None or details is not None:
        row.source_fingerprint = source_fingerprint
        row.details_json = json.dumps(details, ensure_ascii=False) if details is not None else None
    row.updated_at = utcnow()
    session.flush()
    return row


def delete_stage_state(session: Session, chapter_uid: str, stage: str) -> None:
    row = session.get(StageState, (chapter_uid, stage))
    if row is not None:
        session.delete(row)
        session.flush()


def _serialize_stage_state(row: StageState) -> dict[str, Any]:
    details: Any = None
    if row.details_json:
        try:
            details = json.loads(row.details_json)
        except (TypeError, ValueError):
            details = None
    return {
        "stage": row.stage,
        "state": row.state,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "source_fingerprint": row.source_fingerprint,
        "details": details,
    }


def _sidecar_operations(
    session: Session | None,
    uid: str | None,
    existing: dict[str, Any] | None,
) -> dict[str, bool]:
    """Флаги ретуши/апскейла: из sidecar + подтверждённые stage_states в БД."""
    ops = {"retouch": False, "upscale": False}
    if isinstance(existing, dict):
        raw_ops = existing.get("operations")
        if isinstance(raw_ops, dict):
            for key in ops:
                ops[key] = bool(raw_ops.get(key))
        else:
            stages = existing.get("stages")
            if isinstance(stages, dict):
                for key in ops:
                    ops[key] = bool(stages.get(key))
    if session is not None and uid:
        rows = session.scalars(
            select(StageState).where(
                StageState.chapter_uid == uid,
                StageState.stage.in_(("retouch", "upscale")),
            )
        ).all()
        for row in rows:
            if row.stage in ops and row.state == "ready":
                ops[row.stage] = True
    return ops


def set_sidecar_operation(
    entity_dir: str | Path,
    stage: str,
    applied: bool,
    *,
    root: str | Path | None = None,
) -> None:
    """Обновить флаг операции (retouch/upscale) в chapter.json или volume.json."""
    if stage not in ("retouch", "upscale"):
        return
    base = Path(entity_dir)
    side_path = base / "chapter.json"
    if not side_path.is_file() and (base / "volume.json").is_file():
        side_path = base / "volume.json"
    existing = read_json(side_path)
    payload = dict(existing) if isinstance(existing, dict) else {}
    ops = payload.get("operations") if isinstance(payload.get("operations"), dict) else {}
    ops = {"retouch": bool(ops.get("retouch")), "upscale": bool(ops.get("upscale"))}
    ops[stage] = bool(applied)
    payload["operations"] = ops
    stages = payload.get("stages") if isinstance(payload.get("stages"), dict) else {}
    stages[stage] = bool(applied)
    payload["stages"] = stages
    tmp_dir = ensure_tmp_dir(root) if root is not None else None
    write_json_atomic(side_path, payload, tmp_dir=tmp_dir)


def set_stage_state_in_db(
    db_path: str | Path | None,
    uid: str | None,
    stage: str,
    state: str,
    *,
    details: dict[str, Any] | None = None,
    source_fingerprint: str | None = None,
) -> None:
    """Записать stage_state напрямую в SQLite (для студий без ORM-сессии)."""
    if not db_path or not uid:
        return
    db_file = Path(db_path)
    if not db_file.is_file():
        return
    updated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")
    payload = json.dumps(details, ensure_ascii=False) if details is not None else None
    try:
        con = sqlite3.connect(str(db_file), timeout=5.0)
        try:
            con.execute(
                """
                INSERT INTO stage_states (chapter_uid, stage, state, source_fingerprint, details_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(chapter_uid, stage) DO UPDATE SET
                    state = excluded.state,
                    source_fingerprint = COALESCE(excluded.source_fingerprint, stage_states.source_fingerprint),
                    details_json = COALESCE(excluded.details_json, stage_states.details_json),
                    updated_at = excluded.updated_at
                """,
                (uid, stage, state, source_fingerprint, payload, updated),
            )
            con.commit()
        finally:
            con.close()
    except sqlite3.Error:
        pass


def delete_stage_state_in_db(db_path: str | Path | None, uid: str | None, stage: str) -> None:
    if not db_path or not uid:
        return
    db_file = Path(db_path)
    if not db_file.is_file():
        return
    try:
        con = sqlite3.connect(str(db_file), timeout=5.0)
        try:
            con.execute(
                "DELETE FROM stage_states WHERE chapter_uid = ? AND stage = ?",
                (uid, stage),
            )
            con.commit()
        finally:
            con.close()
    except sqlite3.Error:
        pass


def update_translator_page_paths_in_db(
    db_path: str | Path | None,
    replacements: dict[str, str],
) -> int:
    """Обновить pages.file_path после замены/переименования исходников в raw."""
    if not db_path or not replacements:
        return 0
    db_file = Path(db_path)
    if not db_file.is_file():
        return 0
    norm = {_norm_key(old): new for old, new in replacements.items()}
    changed = 0
    try:
        con = sqlite3.connect(str(db_file), timeout=5.0)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                "SELECT id, file_path FROM pages WHERE file_path IS NOT NULL"
            ).fetchall()
            for row in rows:
                new_path = norm.get(_norm_key(row["file_path"]))
                if new_path and new_path != row["file_path"]:
                    con.execute("UPDATE pages SET file_path = ? WHERE id = ?", (new_path, row["id"]))
                    changed += 1
            if changed:
                con.commit()
        finally:
            con.close()
    except sqlite3.Error:
        return 0
    return changed


def stage_states_for_chapters(
    session: Session, chapter_uids: Iterable[str] | None = None
) -> dict[str, dict[str, dict[str, Any]]]:
    """Состояния этапов из stage_states, сгруппированные по chapter_uid."""
    query = select(StageState)
    if chapter_uids is not None:
        uids = [uid for uid in chapter_uids if uid]
        if not uids:
            return {}
        query = query.where(StageState.chapter_uid.in_(uids))
    result: dict[str, dict[str, dict[str, Any]]] = {}
    for row in session.scalars(query).all():
        result.setdefault(row.chapter_uid, {})[row.stage] = _serialize_stage_state(row)
    return result


def _apply_effective_stage_status(
    stages: dict[str, dict[str, Any]],
    states: dict[str, dict[str, Any]],
) -> tuple[list[str], list[str]]:
    """Добавляет в stages поля state/status/upstream_missing, возвращает списки stale и upstream_missing."""
    present = {stage: bool(stages.get(stage, {}).get("present")) for stage in STAGES}
    stale: list[str] = []
    upstream_missing: list[str] = []
    for stage in STAGES:
        item = stages.get(stage)
        if item is None:
            continue
        state = (states.get(stage) or {}).get("state")
        missing = False
        if present.get(stage):
            # raw/retouch/upscale — взаимозаменяемые комплекты исходников:
            # удаление raw не делает готовый апскейл или ретушь «без источника».
            if stage == "final":
                missing = False
        if state == "stale" and stage in ("raw", "retouch", "upscale") and present.get(stage):
            # Старые версии помечали источник устаревшим после удаления raw;
            # готовый комплект страниц самодостаточен.
            state = "ready"
        if state == "stale":
            status = "stale"
            stale.append(stage)
        elif missing:
            status = "upstream_missing"
            upstream_missing.append(stage)
        elif present.get(stage):
            status = state or "ready"
        elif state in ("queued", "downloading", "failed", "pending", "running"):
            status = state
        else:
            status = "absent"
        item["state"] = state
        item["status"] = status
        item["upstream_missing"] = bool(missing)
    for sub in TRANSLATION_SUBSTAGES:
        item = stages.get(sub)
        if item is None:
            continue
        state = (states.get(sub) or {}).get("state")
        if state == "stale":
            stale.append(sub)
            item["status"] = "stale"
        elif item.get("exists"):
            item["status"] = state or "ready"
        else:
            item["status"] = state or "absent"
        item["state"] = state
    return stale, upstream_missing


def _translation_pages_under(
    session: Session | None, chapter: Chapter | None, target_dir: str | Path
) -> int:
    """Сколько страниц переводчика ссылается на файлы внутри target_dir."""
    if session is None or chapter is None:
        return 0
    try:
        from scanlate.translator.models import Page as TranslatorPage, TranslatorChapter
    except Exception:  # pragma: no cover
        return 0
    tch = session.scalar(
        select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
    )
    if tch is None:
        return 0
    target = Path(target_dir)
    count = 0
    for page in session.scalars(
        select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
    ).all():
        if page.file_path and is_within(page.file_path, target):
            count += 1
    return count


def _dependent_downstream_stages(
    session: Session | None,
    chapter: Chapter | None,
    chapter_dir: Path | None,
    stage: str,
) -> list[str]:
    """Этапы, которые реально ломаются/зависят от удаляемого этапа.

    Апскейл/ретушь — самостоятельные комплекты страниц: они не становятся
    устаревшими после удаления raw. Перевод зависит от этапа-источника только
    если его страницы ссылаются на файлы удаляемой папки.
    """
    if chapter_dir is None:
        return []
    if stage in ("raw", "retouch", "upscale"):
        target = chapter_dir / stage
        if _translation_pages_under(session, chapter, target) > 0:
            return [s for s in ("translation_clean", "translation_translated") if stage_stats(chapter_dir, s)["exists"]]
        return []
    if stage in ("translation", "translation_translated", "translation_clean"):
        return ["final"] if stage_stats(chapter_dir, "final")["present"] else []
    return []


def _mark_downstream_stale(session: Session, chapter: Chapter, chapter_dir: Path | None, stage: str) -> None:
    if not chapter.uid or chapter_dir is None:
        return
    for later in _dependent_downstream_stages(session, chapter, chapter_dir, stage):
        if stage_stats(chapter_dir, later)["present"]:
            set_stage_state(session, chapter.uid, later, "stale")


def _refresh_chapter_source_fields(
    session: Session, chapter: Chapter, chapter_dir: Path | None
) -> None:
    """Синхронизирует поля raw_* трекера с лучшим оставшимся комплектом исходников."""
    if chapter_dir is None:
        chapter.raw_path = None
        chapter.raw_status = "none"
        chapter.raw_pages = None
        return
    stage, source_dir, files = structure.chapter_source_pages(chapter_dir)
    if files and stage in ("raw", "retouch", "upscale") and source_dir is not None:
        chapter.raw_path = str(source_dir)
        chapter.raw_status = "ready"
        chapter.raw_pages = len(files)
    elif files and stage == "translation":
        chapter.raw_path = None
        chapter.raw_status = "ready"
        chapter.raw_pages = len(files)
    else:
        chapter.raw_path = None
        chapter.raw_status = "none"
        chapter.raw_pages = None


# --------------------------------------------------------------------------- #
# Выдача состояния библиотеки
# --------------------------------------------------------------------------- #

def clean_project_id_for_uid(uid: str) -> str:
    """ID проекта студии ретуши для главы библиотеки.

    Должен совпадать с ``ProjectStore._pid(f"library:{uid}")`` — по нему
    оболочка открывает нужную главу в разделе «Чистка сканов».
    """
    return hashlib.sha1(f"library:{uid}".encode("utf-8")).hexdigest()[:12]


def _translator_chapter_links(
    session: Session,
    chapter_ids: list[int] | None = None,
) -> dict[int, tuple[int, int]]:
    """Связи каноническая глава -> (translator_title_id, translator_chapter_id)."""
    from scanlate.translator.models import TranslatorChapter

    statement = select(TranslatorChapter)
    if chapter_ids is not None:
        if not chapter_ids:
            return {}
        statement = statement.where(TranslatorChapter.canonical_chapter_id.in_(chapter_ids))
    return {
        int(row.canonical_chapter_id): (int(row.title_id), int(row.id))
        for row in session.scalars(statement).all()
    }


def _chapter_info(
    session: Session,
    root: Path,
    index: LibraryIndex,
    series: Series,
    chapter: Chapter,
    series_dir: Path | None = None,
    *,
    stage_states: dict[str, dict[str, Any]] | None = None,
    thumbs_dir: str | Path | None = None,
    translator_link: tuple[int, int] | None = None,
) -> dict[str, Any]:
    cdir = chapter_dir_existing(root, chapter, index, session=session)
    if cdir is None:
        if series_dir is not None:
            # Планируемый путь не создаём.
            probe_dir = _resolve_chapter_dir(
                root, index, series, chapter, series_dir, create=False, session=session
            )
        else:
            probe_dir = None
    else:
        probe_dir = cdir
    stages: dict[str, Any] = {}
    if cdir is not None:
        stages = chapter_stages_summary(cdir)
    else:
        for stage in STAGES:
            stages[stage] = {
                "stage": stage,
                "path": None,
                "exists": False,
                "present": False,
                "files": 0,
                "bytes": 0,
            }
    translation_parts: dict[str, dict[str, Any]] = {}
    if cdir is not None:
        for key in ("translation_clean", "translation_translated"):
            translation_parts[key] = stage_stats(cdir, key)
            stages[key] = translation_parts[key]
    else:
        for key in ("translation_clean", "translation_translated"):
            translation_parts[key] = {
                "stage": key, "path": None, "exists": False, "present": False, "files": 0, "bytes": 0,
            }
            stages[key] = translation_parts[key]
    states = dict(
        stage_states
        if stage_states is not None
        else stage_states_for_chapters(session, [chapter.uid] if chapter.uid else []).get(chapter.uid or "", {})
    )
    ops = structure.read_operations(cdir) if cdir is not None else {"retouch": False, "upscale": False}
    # Флаги операций могут жить в sidecar даже без строки stage_states.
    for op_stage in ("retouch", "upscale"):
        if ops.get(op_stage):
            if op_stage not in states:
                states[op_stage] = {
                    "stage": op_stage,
                    "state": "ready",
                    "updated_at": None,
                    "source_fingerprint": None,
                    "details": None,
                }
            stages.setdefault(op_stage, stage_stats(cdir, op_stage) if cdir is not None else {})
            if cdir is not None and not stages[op_stage].get("present"):
                stages[op_stage] = stage_stats(cdir, op_stage)
    stale_stages, upstream_missing_stages = _apply_effective_stage_status(stages, states)
    counted_stages = tuple(dict.fromkeys((*STAGES, *TRANSLATION_SUBSTAGES)))
    total_bytes = sum(int(stages[stage]["bytes"]) for stage in counted_stages if stage in stages)
    total_files = sum(int(stages[stage]["files"]) for stage in counted_stages if stage in stages)
    cache_thumb = {"pid": None, "files": 0, "bytes": 0}
    if chapter.uid and thumbs_dir is not None:
        pid = thumb_cache_pid(chapter.uid)
        cache_thumb = {"pid": pid, **tree_stats(Path(thumbs_dir) / pid)}
    layout = structure.chapter_layout(cdir) if cdir is not None else "empty"
    cleaned = ops.get("retouch") or (states.get("retouch") or {}).get("state") == "ready"
    upscaled = ops.get("upscale") or (states.get("upscale") or {}).get("state") == "ready"
    statuses = structure.chapter_statuses(
        cdir,
        in_translation=bool(translator_link),
        translated=bool(chapter.translated),
        cleaned=bool(cleaned),
        upscaled=bool(upscaled),
    )
    return {
        "chapter_id": chapter.id,
        "uid": chapter.uid,
        "series_id": series.id,
        "series_uid": series.uid,
        "number": chapter.number,
        "label": chapter.label,
        "title": chapter.title,
        "kind": chapter.kind,
        "folder_path": str(cdir) if cdir is not None else None,
        "prospective_folder_path": str(probe_dir) if cdir is None and probe_dir is not None else None,
        "folder_exists": cdir is not None,
        "layout": layout,
        "statuses": statuses,
        "stages": stages,
        "translation_parts": translation_parts,
        "stage_states": states,
        "operations": ops,
        "stale_stages": stale_stages,
        "upstream_missing_stages": upstream_missing_stages,
        "total_files": total_files,
        "total_bytes": total_bytes,
        "cache": cache_thumb,
        "raw_status": chapter.raw_status,
        "raw_path": chapter.raw_path,
        "raw_pages": chapter.raw_pages,
        "downloaded": chapter.downloaded,
        "translated": chapter.translated,
        "published": chapter.published,
        # Переходы из библиотеки в единую оболочку без ручного копирования путей.
        "clean_project_id": clean_project_id_for_uid(chapter.uid) if chapter.uid else None,
        "translator_title_id": translator_link[0] if translator_link else None,
        "translator_chapter_id": translator_link[1] if translator_link else None,
    }


def list_library(
    session: Session,
    root: str | Path,
    *,
    thumbs_dir: str | Path | None = None,
    series_id: int | None = None,
) -> list[dict[str, Any]]:
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    series_statement = select(Series).order_by(Series.id)
    if series_id is not None:
        series_statement = series_statement.where(Series.id == series_id)
    series_list = list(session.scalars(series_statement).all())
    chapter_statement = select(Chapter).order_by(Chapter.number, Chapter.id)
    if series_id is not None:
        chapter_statement = chapter_statement.where(Chapter.series_id == series_id)
    all_chapters = list(session.scalars(chapter_statement).all())
    states_by_uid = stage_states_for_chapters(session, [c.uid for c in all_chapters if c.uid])
    translator_links = _translator_chapter_links(session, [c.id for c in all_chapters])
    chapters_by_series: dict[int, list[Chapter]] = {}
    for chapter in all_chapters:
        chapters_by_series.setdefault(chapter.series_id, []).append(chapter)
    result: list[dict[str, Any]] = []
    for series in series_list:
        sdir = _resolve_series_dir(root_path, index, series, create=False, session=session)
        sdir_exists = sdir.is_dir()
        chapters = chapters_by_series.get(series.id, [])
        chapter_items = [
            _chapter_info(
                session,
                root_path,
                index,
                series,
                chapter,
                sdir,
                stage_states=states_by_uid.get(chapter.uid or "", {}),
                thumbs_dir=thumbs_dir,
                translator_link=translator_links.get(chapter.id),
            )
            for chapter in chapters
        ]
        # Тома серии (может быть пустым списком для старых серий).
        try:
            from .volumes import list_volumes

            volume_items = list_volumes(session, root_path, series_id=series.id)
        except Exception:
            volume_items = []
        total_bytes = (
            sum(item["total_bytes"] for item in chapter_items)
            + sum(int(v.get("total_bytes") or 0) for v in volume_items)
        )
        total_files = (
            sum(item["total_files"] for item in chapter_items)
            + sum(int(v.get("total_files") or 0) for v in volume_items)
        )
        result.append(
            {
                "series_id": series.id,
                "uid": series.uid,
                "title_original": series.title_original,
                "title_ru": series.title_ru,
                "name": _series_proposed_name(series),
                "platform": series.platform,
                "folder_path": str(sdir) if sdir_exists else None,
                "prospective_folder_path": str(sdir),
                "folder_exists": sdir_exists,
                "total_bytes": total_bytes,
                "total_files": total_files,
                "cache_bytes": sum(int(item["cache"]["bytes"]) for item in chapter_items),
                "cache_files": sum(int(item["cache"]["files"]) for item in chapter_items),
                "chapters": chapter_items,
                "volumes": volume_items,
            }
        )
    return result


def library_summary(
    session: Session,
    root: str | Path,
    *,
    thumbs_dir: str | Path | None = None,
) -> dict[str, Any]:
    series_list = list_library(session, root, thumbs_dir=thumbs_dir)
    chapters = [ch for s in series_list for ch in s["chapters"]]
    return {
        "library_root": str(Path(root).expanduser().resolve(strict=False)),
        "series_count": len(series_list),
        "chapters_count": len(chapters),
        "total_bytes": sum(s["total_bytes"] for s in series_list),
        "total_files": sum(s["total_files"] for s in series_list),
        "disk": disk_usage(Path(root)),
        "series": series_list,
    }


def get_chapter_library_info(
    session: Session,
    root: str | Path,
    chapter_id: int,
    *,
    thumbs_dir: str | Path | None = None,
) -> dict[str, Any]:
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise NotFoundError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    sdir = (
        _resolve_series_dir(root_path, index, series, create=False, session=session, chapter=chapter)
        if series
        else None
    )
    states = stage_states_for_chapters(session, [chapter.uid] if chapter.uid else []).get(chapter.uid or "", {})
    translator_link = _translator_chapter_links(session, [chapter.id]).get(chapter.id)
    info = _chapter_info(
        session,
        root_path,
        index,
        series,
        chapter,
        sdir,
        stage_states=states,
        thumbs_dir=thumbs_dir,
        translator_link=translator_link,
    )
    if series is not None:
        info["series_title"] = _series_proposed_name(series)
    return info


# --------------------------------------------------------------------------- #
# Удаление этапов
# --------------------------------------------------------------------------- #

def _delete_path(path: Path, root: Path, *, to_trash: bool = False) -> dict[str, Any]:
    """Удалить путь (или переместить в корзину библиотеки при to_trash=True)."""
    ensure_within_root(path, root)
    if not path.exists():
        return {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
    if to_trash:
        return move_to_trash(path, root)
    stats = tree_stats(path)
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(_fs(path))
    else:
        try:
            os.unlink(_fs(path))
        except OSError:
            pass
    return {
        "files": stats["files"],
        "bytes": stats["bytes"],
        "removed": True,
        "trashed_path": None,
    }


def translation_legacy_protection(chapter_dir: str | Path | None) -> dict[str, Any]:
    """Признаки legacy-главы, у которой исходники есть только в translation.

    Такие главы пришли из переводчика до библиотечной миграции: папок
    raw/retouch/upscale у них может не быть, а входные страницы лежат прямо в
    ``translation/``. Удаление всего этапа translation требует отдельного
    подтверждения (confirm_legacy/allow_legacy), чтобы не потерять исходники
    случайным кликом.
    """
    if chapter_dir is None:
        return {"protected": False, "has_input_pages": False, "has_upstream": False}
    cdir = Path(chapter_dir)
    trans = cdir / "translation"
    has_input = False
    if trans.is_dir():
        try:
            has_input = any(
                child.is_file()
                and not child.name.startswith(".")
                and child.suffix.lower() in IMAGE_EXTENSIONS
                for child in trans.iterdir()
            )
        except OSError:
            has_input = False
    has_upstream = structure.has_canonical_sources(cdir) or any(
        structure.has_images(cdir / stage) for stage in structure.LEGACY_SOURCE_STAGES
    )
    return {
        "protected": bool(has_input and not has_upstream),
        "has_input_pages": has_input,
        "has_upstream": has_upstream,
    }


def _stage_delete_warnings(
    chapter: Chapter | None,
    cdir: Path | None,
    stage: str,
    *,
    removed_likely: bool,
    to_trash: bool = False,
    root: str | Path | None = None,
    session: Session | None = None,
) -> list[str]:
    present = {s: bool(cdir and stage_stats(cdir, s)["present"]) for s in STAGES}
    legacy = translation_legacy_protection(cdir) if stage == "translation" else {"protected": False}
    warnings: list[str] = []
    if to_trash and removed_likely:
        trash_label = str(trash_root(root)) if root is not None else "библиотеки (.trash)"
        warnings.append(
            f"Файлы этапа будут перемещены в корзину {trash_label}, а не удалены безвозвратно."
        )
    if stage in ("raw", "retouch", "upscale", "final"):
        legacy_dir = cdir is not None and (cdir / stage).is_dir() and stage in ("retouch", "upscale")
        if stage in ("retouch", "upscale") and not legacy_dir:
            warnings.append(
                "Файлы уже находятся в raw и не удаляются. Будет сброшена только отметка о выполненной операции."
            )
            return warnings
        if removed_likely and not to_trash:
            warnings.append("Файлы этапа будут удалены безвозвратно (без корзины).")
        if cdir is not None and stage in STAGE_ORDER and removed_likely:
            downstream = _dependent_downstream_stages(session, chapter, cdir, stage)
            if downstream:
                labels = ", ".join(downstream)
                warnings.append(
                    f"Следующие этапы зависят от удаляемого источника и будут помечены как устаревшие: {labels}."
                )
        if stage == "raw":
            warnings.append(
                "Папка raw будет удалена, отметки о ретуши и апскейле сброшены. "
                "Флаги трекера «Скачено / Переведена / Выложена» сохранятся."
            )
        elif stage == "retouch":
            warnings.append(
                "Удаляется старая отдельная папка retouch; отметка о ретуши в raw будет сброшена. "
                "Маски на SSD сохранятся."
            )
        elif stage == "upscale":
            warnings.append(
                "Удаляется старая отдельная папка upscale; отметка об апскейле в raw будет сброшена."
            )
        elif stage == "final":
            if to_trash and removed_likely:
                warnings.append("Готовые развороты будут перемещены в корзину; остальные этапы не затрагиваются.")
            else:
                warnings.append("Готовые развороты будут удалены; остальные этапы не затрагиваются.")
        return warnings
    # Этапы переводчика
    warnings.append("Удаление выполняется сервисом переводчика в том же приложении.")
    if stage == "translation_clean":
        if removed_likely and not to_trash:
            warnings.append("Файлы этапа будут удалены безвозвратно (без корзины).")
        warnings.append(
            "Папка clean (включая устаревшие *_undo_backup_*) и пути clean_path у страниц будут очищены, "
            "статусы страниц пересчитаны. Тексты, translated и JSON сохранятся."
        )
    elif stage == "translation_translated":
        if removed_likely and not to_trash:
            warnings.append("Файлы этапа будут удалены безвозвратно (без корзины).")
        warnings.append(
            "Запечённые страницы translated будут удалены, статусы done пересчитаны. "
            "Тексты и clean сохранятся."
        )
    elif stage == "translation":
        if removed_likely and not to_trash:
            warnings.append("Файлы этапа будут удалены безвозвратно (без корзины).")
        warnings.append(
            "Вся папка translation (входные страницы, clean, translated, JSON), запись главы в БД переводчика "
            "со страницами и блоками и связь с трекером будут удалены. Глоссарий тайтла и другие этапы не затрагиваются."
        )
        if legacy.get("protected"):
            warnings.append(
                "Legacy-глава: исходники перевода есть только в translation (нет raw/retouch/upscale). "
                "Удаление этапа защищено и требует отдельного подтверждения confirm_legacy."
            )
        elif not present.get("raw") and legacy.get("has_upstream") is False:
            warnings.append(
                "Входные страницы этой главы есть только в translation — исходники перевода будут потеряны безвозвратно."
            )
        if present.get("final"):
            warnings.append("Этап final останется на диске и будет помечен как устаревший.")
    return warnings


def delete_stage(
    session: Session,
    root: str | Path,
    chapter_id: int,
    stage: str,
    *,
    dry_run: bool = False,
    to_trash: bool = False,
    confirm_legacy: bool = False,
) -> dict[str, Any]:
    """Явное удаление этапа главы. Возвращает сводку освобождённого места.

    to_trash=True перемещает файлы этапа в корзину библиотеки вместо
    безвозвратного удаления. Для legacy-глав (исходники только в translation)
    удаление всего этапа translation требует confirm_legacy=True.
    """
    if stage == "clean":
        stage = "translation_clean"
    elif stage == "translated":
        stage = "translation_translated"
    if stage not in (*TRACKER_MUTABLE_STAGES, *TRANSLATION_SUBSTAGES, "translation"):
        raise LibraryError(f"Неизвестный этап: {stage}")
    root_path = Path(root).expanduser().resolve(strict=False)
    chapter = session.get(Chapter, chapter_id)
    if chapter is None:
        raise NotFoundError("Глава не найдена")
    series = session.get(Series, chapter.series_id)
    index = scan_library(root_path)
    cdir = chapter_dir_existing(root_path, chapter, index, session=session)
    if cdir is None and stage != "raw":
        return {
            "chapter_id": chapter.id,
            "stage": stage,
            "label": STAGE_LABELS[stage],
            "path": None,
            "removed": False,
            "present": False,
            "files": 0,
            "bytes": 0,
            "freed_bytes": 0,
            "to_trash": bool(to_trash),
            "legacy_protected": False,
            "requires_legacy_confirmation": False,
            "trashed_path": None,
            "warnings": [],
        }
    target = stage_dir(cdir, stage) if cdir is not None else None
    if target is not None:
        ensure_within_root(target, root_path)
    stats = tree_stats(target) if target is not None else {"exists": False, "files": 0, "bytes": 0}
    if stage in ("retouch", "upscale") and cdir is not None:
        # Это операция над raw: удаляем только старую папку этапа, если она есть,
        # а факт операции хранится в метаданных.
        legacy_dir = cdir / stage
        stats = tree_stats(legacy_dir) if legacy_dir.is_dir() else {"exists": False, "files": 0, "bytes": 0}
        op_applied = bool(stage_stats(cdir, stage).get("applied"))
        removed_likely = bool(stats["exists"]) or op_applied
    else:
        removed_likely = bool(stats["exists"])
    if stage in STAGES:
        present_likely = bool(cdir is not None and stage_stats(cdir, stage)["present"])
    else:
        present_likely = removed_likely
    legacy = translation_legacy_protection(cdir) if stage == "translation" else {"protected": False}
    protected = bool(legacy.get("protected"))
    warnings = _stage_delete_warnings(
        chapter,
        cdir,
        stage,
        removed_likely=removed_likely,
        to_trash=to_trash,
        root=root_path,
        session=session,
    )
    preview = {
        "chapter_id": chapter.id,
        "stage": stage,
        "label": STAGE_LABELS[stage],
        "path": str(target) if target is not None else None,
        "removed": removed_likely,
        "present": present_likely,
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "freed_bytes": int(stats["bytes"]) if dry_run else 0,
        "to_trash": bool(to_trash),
        "legacy_protected": protected,
        "requires_legacy_confirmation": protected,
        "trashed_path": None,
        "warnings": warnings,
    }
    if dry_run:
        return preview
    if protected and not confirm_legacy:
        raise LibraryError(
            "Legacy-глава: исходники перевода есть только в translation. "
            "Для удаления этапа подтвердите операцию отдельно (confirm_legacy)."
        )
    if stage == "raw":
        freed = (
            _delete_path(target, root_path, to_trash=to_trash)
            if target is not None
            else {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
        )
        # Исходники удалены — операции над ними больше не актуальны.
        if cdir is not None:
            for op_stage in ("retouch", "upscale"):
                set_sidecar_operation(cdir, op_stage, False, root=root_path)
        if chapter.uid:
            for key in ("raw", "retouch", "upscale"):
                delete_stage_state(session, chapter.uid, key)
        _refresh_chapter_source_fields(session, chapter, cdir)
        if chapter.uid:
            if freed["removed"]:
                _mark_downstream_stale(session, chapter, cdir, "raw")
        session.flush()
        if cdir is not None:
            refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
        return {
            **preview,
            "removed": freed["removed"],
            "files": freed["files"],
            "bytes": freed["bytes"],
            "freed_bytes": freed["bytes"],
            "trashed_path": freed.get("trashed_path"),
        }
    if stage in ("retouch", "upscale"):
        assert cdir is not None
        legacy_dir = cdir / stage
        freed = (
            _delete_path(legacy_dir, root_path, to_trash=to_trash)
            if legacy_dir.is_dir()
            else {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
        )
        set_sidecar_operation(cdir, stage, False, root=root_path)
        if chapter.uid:
            delete_stage_state(session, chapter.uid, stage)
            if freed["removed"]:
                _mark_downstream_stale(session, chapter, cdir, stage)
        session.flush()
        refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
        return {
            **preview,
            "removed": bool(freed["removed"] or preview["present"]),
            "files": freed["files"],
            "bytes": freed["bytes"],
            "freed_bytes": freed["bytes"],
            "trashed_path": freed.get("trashed_path"),
        }
    if stage == "final":
        assert target is not None and cdir is not None
        freed = _delete_path(target, root_path, to_trash=to_trash)
        if chapter.uid:
            delete_stage_state(session, chapter.uid, stage)
        refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
        return {
            **preview,
            "removed": freed["removed"],
            "files": freed["files"],
            "bytes": freed["bytes"],
            "freed_bytes": freed["bytes"],
            "trashed_path": freed.get("trashed_path"),
        }
    # Этапы переводчика — единая реализация удаления в scanlate.library.translation.
    assert target is not None and cdir is not None
    link = session.scalar(select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id))
    if link is None:
        if stage == "translation_clean":
            freed = _delete_clean_for_chapter(
                session, root_path, chapter, cdir, to_trash=to_trash
            )
        else:
            freed = _delete_translated_for_chapter(
                session, root_path, chapter, cdir, to_trash=to_trash
            )
        return {
            **preview,
            "removed": freed["removed"],
            "files": freed["files"],
            "bytes": freed["bytes"],
            "freed_bytes": freed["bytes"],
            "trashed_path": freed.get("trashed_path"),
        }
    translator_chapter_id = link.translator_chapter_id
    from .translation import delete_chapter_stage

    payload = delete_chapter_stage(
        translator_chapter_id,
        stage,
        confirm=True,
        root=root_path,
        to_trash=to_trash,
        allow_legacy=confirm_legacy,
    )
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, dict):
        raise LibraryError("Переводчик не вернул результат удаления этапа")
    freed = {
        "files": int(result.get("files") or 0),
        "bytes": int(result.get("bytes") or 0),
        "removed": bool(result.get("removed")),
        "trashed_path": result.get("trashed_path"),
    }
    if stage == "translation":
        session.execute(
            delete(ChapterLink).where(ChapterLink.translator_chapter_id == translator_chapter_id)
        )
    if chapter.uid:
        if stage == "translation":
            keys = ["translation", "translation_clean", "translation_translated"]
        elif stage == "translation_clean":
            keys = ["translation_clean"]
        else:
            keys = ["translation_translated"]
        for key in keys:
            delete_stage_state(session, chapter.uid, key)
        if stage == "translation_translated":
            _mark_downstream_stale(session, chapter, cdir, "translation_translated")
    session.flush()
    refresh_chapter_sidecar(cdir, root=root_path, session=session, chapter=chapter, series=series)
    return {
        **preview,
        "removed": freed["removed"],
        "files": freed["files"],
        "bytes": freed["bytes"],
        "freed_bytes": freed["bytes"],
        "trashed_path": freed["trashed_path"],
    }


def _delete_clean_for_chapter(
    session: Session,
    root_path: Path,
    chapter: Chapter,
    cdir: Path,
    *,
    to_trash: bool,
) -> dict[str, Any]:
    """Удаляет clean-папку главы и очищает ссылки clean_path у страниц."""
    target = structure.chapter_clean_dir(cdir)
    ensure_within_root(target, root_path)
    if not target.is_dir():
        return {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
    freed = _delete_path(target, root_path, to_trash=to_trash)
    try:
        from scanlate.translator.models import (
            Page as TranslatorPage,
            TextBlock,
            TranslatorChapter,
        )

        tch = session.scalar(
            select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
        )
        if tch is None:
            link = session.scalar(
                select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
            )
            if link is not None:
                tch = session.get(TranslatorChapter, int(link.translator_chapter_id))
        if tch is not None:
            pages = session.scalars(
                select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
            ).all()
            for page in pages:
                old_status = str(page.status or "")
                new_status = old_status
                if old_status != "done":
                    blocks = session.scalars(
                        select(TextBlock).where(TextBlock.page_id == page.id)
                    ).all()
                    has_rus = any(bool((block.rus_text or "").strip()) for block in blocks)
                    if has_rus:
                        new_status = "translated"
                    elif blocks:
                        new_status = "detected"
                    else:
                        new_status = "raw"
                page.clean_path = None
                page.status = new_status
    except Exception:  # noqa: BLE001 - переводчик может быть не инициализирован
        pass
    if chapter.uid:
        delete_stage_state(session, chapter.uid, "translation_clean")
    session.flush()
    series = session.get(Series, chapter.series_id)
    refresh_chapter_sidecar(
        cdir, root=root_path, session=session, chapter=chapter, series=series
    )
    return freed


def _delete_translated_for_chapter(
    session: Session,
    root_path: Path,
    chapter: Chapter,
    cdir: Path,
    *,
    to_trash: bool,
) -> dict[str, Any]:
    """Удаляет translated-папку главы и пересчитывает статусы done-страниц."""
    target = structure.chapter_translated_dir(cdir)
    ensure_within_root(target, root_path)
    if not target.is_dir():
        return {"files": 0, "bytes": 0, "removed": False, "trashed_path": None}
    freed = _delete_path(target, root_path, to_trash=to_trash)
    try:
        from scanlate.translator.models import (
            Page as TranslatorPage,
            TextBlock,
            TranslatorChapter,
        )

        tch = session.scalar(
            select(TranslatorChapter).where(TranslatorChapter.canonical_chapter_id == chapter.id)
        )
        if tch is None:
            link = session.scalar(
                select(ChapterLink).where(ChapterLink.tracker_chapter_id == chapter.id)
            )
            if link is not None:
                tch = session.get(TranslatorChapter, int(link.translator_chapter_id))
        if tch is not None:
            pages = session.scalars(
                select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
            ).all()
            for page in pages:
                if str(page.status or "") != "done":
                    continue
                blocks = session.scalars(
                    select(TextBlock).where(TextBlock.page_id == page.id)
                ).all()
                has_rus = any(bool((block.rus_text or "").strip()) for block in blocks)
                if has_rus:
                    page.status = "translated"
                elif blocks:
                    page.status = "detected"
                else:
                    page.status = "raw"
    except Exception:  # noqa: BLE001
        pass
    if chapter.uid:
        delete_stage_state(session, chapter.uid, "translation_translated")
    session.flush()
    series = session.get(Series, chapter.series_id)
    refresh_chapter_sidecar(
        cdir, root=root_path, session=session, chapter=chapter, series=series
    )
    return freed


def delete_series_stage(
    session: Session,
    root: str | Path,
    series_id: int,
    stage: str,
    *,
    dry_run: bool = False,
    to_trash: bool = False,
) -> dict[str, Any]:
    """Массовое удаление папок raw или clean у всех глав тайтла.

    Без ``dry_run`` возвращает фактически освобождённый объём. Для ``clean``
    дополнительно очищаются ``pages.clean_path`` и пересчитываются статусы
    страниц; для ``raw`` сбрасываются отметки ретуши/апскейла.
    """
    key = str(stage or "").strip().lower()
    if key in ("clean", "translation_clean"):
        key = "clean"
        canonical_stage = "translation_clean"
    elif key == "raw":
        canonical_stage = "raw"
    else:
        raise LibraryError("Массово можно удалять только этапы raw и clean")

    root_path = Path(root).expanduser().resolve(strict=False)
    series = session.get(Series, series_id)
    if series is None:
        raise NotFoundError("Тайтл не найден")
    chapters = list(
        session.scalars(
            select(Chapter)
            .where(Chapter.series_id == series_id)
            .order_by(Chapter.number, Chapter.id)
        ).all()
    )
    index = scan_library(root_path)
    items: list[dict[str, Any]] = []
    total_files = 0
    total_bytes = 0
    total_removed = False
    trashed_paths: list[str] = []
    for chapter in chapters:
        cdir = chapter_dir_existing(root_path, chapter, index, session=session)
        if cdir is None or not cdir.is_dir():
            continue
        target = structure.chapter_clean_dir(cdir) if key == "clean" else stage_dir(cdir, "raw")
        ensure_within_root(target, root_path)
        stats = tree_stats(target)
        if not stats["exists"]:
            continue
        if dry_run:
            freed = {
                "files": int(stats["files"]),
                "bytes": int(stats["bytes"]),
                "removed": True,
                "trashed_path": None,
            }
        elif key == "raw":
            result = delete_stage(
                session, root_path, chapter.id, "raw", to_trash=to_trash
            )
            freed = {
                "files": int(result.get("files") or 0),
                "bytes": int(result.get("bytes") or 0),
                "removed": bool(result.get("removed")),
                "trashed_path": result.get("trashed_path"),
            }
        else:
            freed = _delete_clean_for_chapter(
                session, root_path, chapter, cdir, to_trash=to_trash
            )
        total_files += int(freed["files"])
        total_bytes += int(freed["bytes"])
        removed = bool(freed["removed"])
        total_removed = total_removed or removed
        if freed.get("trashed_path"):
            trashed_paths.append(str(freed["trashed_path"]))
        items.append(
            {
                "chapter_id": chapter.id,
                "label": chapter.label,
                "path": str(target),
                "files": int(freed["files"]),
                "bytes": int(freed["bytes"]),
                "removed": removed,
                "trashed_path": freed.get("trashed_path"),
            }
        )
    warnings: list[str] = []
    if to_trash and total_bytes > 0:
        trash_label = str(trash_root(root_path))
        warnings.append(
            f"Файлы этапа всех глав тайтла будут перемещены в корзину {trash_label}, а не удалены безвозвратно."
        )
    elif total_bytes > 0:
        warnings.append("Файлы этапа будут удалены безвозвратно (без корзины).")
    if key == "raw":
        warnings.append(
            "Будут удалены папки raw у глав тайтла, отметки о ретуши и апскейле сбросятся. "
            "Флаги трекера «Скачено / Переведена / Выложена» сохранятся."
        )
    else:
        warnings.append(
            "Будут удалены папки clean у глав тайтла, пути clean_path у страниц будут очищены, "
            "статусы страниц пересчитаны. Тексты, translated и JSON сохранятся."
        )
    result = {
        "series_id": series.id,
        "series_title": _series_proposed_name(series),
        "stage": key,
        "label": STAGE_LABELS[canonical_stage],
        "path": None,
        "chapters_total": len(chapters),
        "chapters_affected": len(items),
        "items": items,
        "removed": total_removed,
        "present": bool(items),
        "files": total_files,
        "bytes": total_bytes,
        "freed_bytes": total_bytes,
        "to_trash": bool(to_trash),
        "legacy_protected": False,
        "requires_legacy_confirmation": False,
        "trashed_path": trashed_paths[0] if trashed_paths else None,
        "trashed_paths": trashed_paths,
        "warnings": warnings,
    }
    return result


# --------------------------------------------------------------------------- #
# Мусор
# --------------------------------------------------------------------------- #

def _owner_sets(session: Session | None) -> tuple[set[str], set[str], set[str]]:
    if session is None:
        return set(), set(), set()
    series_uids = {str(s.uid) for s in session.scalars(select(Series)).all() if s.uid}
    chapter_uids = {str(c.uid) for c in session.scalars(select(Chapter)).all() if c.uid}
    raw_paths = {
        _norm_key(c.raw_path)
        for c in session.scalars(select(Chapter).where(Chapter.raw_path.is_not(None))).all()
        if c.raw_path
    }
    return series_uids, chapter_uids, raw_paths


def find_garbage(session: Session | None, root: str | Path) -> dict[str, Any]:
    root_path = Path(root).expanduser().resolve(strict=False)
    index = scan_library(root_path)
    series_uids, chapter_uids, raw_paths = _owner_sets(session)
    items: list[dict[str, Any]] = []

    def add(kind: str, path: Path, reason: str, *, recurse: bool = True) -> None:
        stats = tree_stats(path) if (recurse and path.is_dir()) else (
            {"exists": path.exists(), "files": 1 if path.is_file() else 0,
             "bytes": path.stat().st_size if path.is_file() else 0}
        )
        items.append(
            {
                "type": kind,
                "path": str(path),
                "reason": reason,
                "size_bytes": stats["bytes"],
                "files": stats["files"],
            }
        )

    # 1. Временные каталоги .tmp
    tmp = root_path / ".tmp"
    if tmp.is_dir():
        try:
            children = sorted(tmp.iterdir(), key=lambda p: p.name)
        except OSError:
            children = []
        for child in children:
            add("tmp", child, "Временный файл/каталог в .tmp")

    # 2. Осиротевшие папки серий/глав и пустые папки
    for sdir in index.series_dirs:
        sidecar = read_json(sdir / "series.json")
        suid = str(sidecar.get("uid")) if isinstance(sidecar, dict) and sidecar.get("uid") else None
        series_orphan = False
        if session is not None:
            if suid is None or suid not in series_uids:
                add("orphan_series", sdir, "Папка серии без записи в БД")
                series_orphan = True
        if series_orphan:
            continue
        chapters_dir = sdir / "chapters"
        if chapters_dir.is_dir():
            for cdir in sorted((p for p in chapters_dir.iterdir() if p.is_dir()), key=lambda p: p.name):
                cside = read_json(cdir / "chapter.json")
                cuid = str(cside.get("uid")) if isinstance(cside, dict) and cside.get("uid") else None
                is_owner = False
                if session is not None:
                    is_owner = (cuid is not None and cuid in chapter_uids) or any(
                        rp == _norm_key(cdir) or rp.startswith(_norm_key(cdir) + os.sep)
                        for rp in raw_paths
                    )
                else:
                    is_owner = cuid is not None
                if not is_owner:
                    add("orphan_chapter", cdir, "Папка главы без записи в БД")
                    continue
                # Файлы не из известных расширений и мусор в этапах
                for stage in TRACKER_MUTABLE_STAGES:
                    sphase = cdir / stage
                    if sphase.is_dir():
                        for child in sphase.iterdir():
                            if child.is_file() and child.suffix.lower() not in IMAGE_EXTENSIONS:
                                add("unexpected_file", child, f"Посторонний файл в этапе {stage}", recurse=False)
                # В корне главы разрешены chapter.json и JSON/TXT-скрипты диалогов.
                for child in cdir.iterdir():
                    if (
                        child.is_file()
                        and child.name.casefold() != "chapter.json"
                        and child.suffix.lower() not in TEXT_EXTENSIONS
                    ):
                        add("unexpected_file", child, "Посторонний файл в папке главы", recurse=False)
                # Внутренности translation: разрешены изображения, json/txt, clean/translated
                trans = cdir / "translation"
                if trans.is_dir():
                    for dirpath, dirnames, filenames in os.walk(_fs(trans)):
                        real = dirpath[4:] if dirpath.startswith("\\\\?\\") else dirpath
                        for fname in filenames:
                            fp = Path(real) / fname
                            if fp.suffix.lower() not in ALLOWED_LIBRARY_EXTENSIONS:
                                add("unexpected_file", fp, "Посторонний файл в translation", recurse=False)
            # Пустые папки (снизу вверх)
            for dirpath, dirnames, filenames in os.walk(_fs(sdir), topdown=False):
                real = dirpath[4:] if dirpath.startswith("\\\\?\\") else dirpath
                p = Path(real)
                try:
                    if not dirnames and not filenames and p != sdir and p != chapters_dir:
                        add("empty_dir", p, "Пустая папка", recurse=False)
                except OSError:
                    continue
        for child in sdir.iterdir():
            if child.is_file() and child.name.casefold() != "series.json":
                add("unexpected_file", child, "Посторонний файл в папке серии", recurse=False)

    # 3. Файлы/папки верхнего уровня серии вне series/
    sroot = root_path / "series"
    if sroot.is_dir():
        for child in sroot.iterdir():
            if child.is_file():
                add("unexpected_file", child, "Файл вне папок серий", recurse=False)
    # 4. Пустые папки в корне series / chapters без sidecar? (orphan уже покрыт)

    # Дедупликация по пути
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for item in items:
        key = _norm_key(item["path"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return {
        "library_root": str(root_path),
        "items": unique,
        "total_items": len(unique),
        "total_bytes": sum(i["size_bytes"] for i in unique),
    }


def clean_garbage(
    session: Session | None,
    root: str | Path,
    paths: Iterable[str | Path] | None = None,
    *,
    apply: bool = False,
    to_trash: bool = False,
) -> dict[str, Any]:
    """Удалить выбранные элементы мусора (или все найденные). Без apply — dry-run.

    При to_trash=True элементы перемещаются в корзину библиотеки (`.trash`).
    """
    root_path = Path(root).expanduser().resolve(strict=False)
    report = find_garbage(session, root_path)
    by_key = {_norm_key(item["path"]): item for item in report["items"]}
    if paths is None:
        selected = list(report["items"])
    else:
        selected = []
        for value in paths:
            p = Path(value).expanduser()
            if not p.is_absolute():
                p = root_path / p
            key = _norm_key(p)
            if key in by_key:
                selected.append(by_key[key])
            else:
                raise LibraryError(f"Путь не найден среди элементов мусора: {value}")
    result_items: list[dict[str, Any]] = []
    total = 0
    freed_permanent = 0
    trashed_bytes = 0
    for item in selected:
        path = Path(item["path"])
        ensure_within_root(path, root_path)
        removed = False
        trashed_path = None
        if apply:
            deleted = _delete_path(path, root_path, to_trash=to_trash)
            removed = bool(deleted["removed"])
            trashed_path = deleted.get("trashed_path")
            if removed:
                if trashed_path:
                    trashed_bytes += int(item["size_bytes"])
                else:
                    freed_permanent += int(item["size_bytes"])
        else:
            removed = path.exists()
        total += int(item["size_bytes"])
        result_items.append(
            {
                **item,
                "deleted": bool(apply and removed),
                "trashed_path": trashed_path,
            }
        )
    return {
        "applied": apply,
        "library_root": str(root_path),
        "to_trash": bool(to_trash),
        "items": result_items,
        "total_items": len(result_items),
        "total_bytes": total,
        "freed_bytes": freed_permanent if apply else 0,
        "trashed_bytes": trashed_bytes if apply else 0,
    }


def cleanup_tmp(root: str | Path) -> int:
    """Очистить <library_root>/.tmp (безопасно для пустого/отсутствующего)."""
    tmp = tmp_root(root)
    removed = 0
    if not tmp.is_dir():
        return 0
    for child in tmp.iterdir():
        try:
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(_fs(child))
            else:
                os.unlink(_fs(child))
            removed += 1
        except OSError:
            continue
    return removed


def cache_overview(session: Session | None, root: str | Path, thumbs_dir: str | Path) -> dict[str, Any]:
    """Сводка кэшей и корзины: миниатюры на SSD, временные файлы .tmp и .trash на HDD."""
    thumbs_path = Path(thumbs_dir)
    tmp_path = tmp_root(root)
    thumbs = {"path": str(thumbs_path), **tree_stats(thumbs_path)}
    tmp = {"path": str(tmp_path), **tree_stats(tmp_path)}
    trash = trash_overview(root)
    return {
        "thumbnails": thumbs,
        "tmp": tmp,
        "trash": trash,
        "total_files": int(thumbs["files"]) + int(tmp["files"]),
        "total_bytes": int(thumbs["bytes"]) + int(tmp["bytes"]),
    }


def _clear_directory(path: Path, guard_root: Path) -> dict[str, Any]:
    """Удалить всё содержимое папки, оставив саму папку (если она есть)."""
    ensure_within_root(path, guard_root)
    stats = tree_stats(path)
    removed_files = 0
    removed_bytes = 0
    if not path.is_dir():
        return {"removed": False, "files": 0, "bytes": 0}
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
    }


def clear_cache(
    session: Session,
    root: str | Path,
    thumbs_dir: str | Path,
    *,
    target: str = "thumbs",
    chapter_id: int | None = None,
    apply: bool = False,
) -> dict[str, Any]:
    """Очистка кэша миниатюр (весь или одной главы) либо временных файлов .tmp.

    Без apply — предварительный просмотр. Операция безопасна: кэш регенерируется.
    """
    if target not in ("thumbs", "tmp"):
        raise LibraryError(f"Неизвестный вид кэша: {target}")
    root_path = Path(root).expanduser().resolve(strict=False)
    thumbs_path = Path(thumbs_dir)
    if target == "tmp":
        if chapter_id is not None:
            raise LibraryError("Временные файлы .tmp нельзя очистить только для одной главы")
        path = tmp_root(root_path)
        ensure_within_root(path, root_path)
        guard = root_path
        stats = tree_stats(path)
        scope = "tmp"
        chapter = None
    else:
        if chapter_id is not None:
            chapter = session.get(Chapter, chapter_id)
            if chapter is None:
                raise NotFoundError("Глава не найдена")
            if not chapter.uid:
                return {
                    "target": "thumbs",
                    "scope": "chapter",
                    "chapter_id": chapter.id,
                    "path": None,
                    "applied": False,
                    "removed": False,
                    "files": 0,
                    "bytes": 0,
                    "freed_bytes": 0,
                    "message": "У главы нет UID — кэш миниатюр для неё не найден.",
                }
            path = thumbs_path / thumb_cache_pid(chapter.uid)
            stats = tree_stats(path)
            guard = thumbs_path
            scope = "chapter"
        else:
            chapter = None
            path = thumbs_path
            stats = tree_stats(path)
            guard = thumbs_path.parent
            scope = "all"
    preview = {
        "target": target,
        "scope": scope,
        "chapter_id": chapter.id if chapter is not None else None,
        "path": str(path),
        "applied": False,
        "removed": bool(stats["exists"]),
        "files": int(stats["files"]),
        "bytes": int(stats["bytes"]),
        "freed_bytes": 0 if not apply else int(stats["bytes"]),
        "message": "Кэш миниатюр безопасно регенерируется при следующем открытии."
        if target == "thumbs"
        else "Будут удалены временные файлы и папки незавершённых задач.",
    }
    if not apply:
        preview["freed_bytes"] = int(stats["bytes"])
        return preview
    if scope == "chapter":
        result = _delete_path(path, guard)
    else:
        result = _clear_directory(path, guard)
    return {
        **preview,
        "applied": True,
        "removed": result["removed"],
        "files": result["files"],
        "bytes": result["bytes"],
        "freed_bytes": result["bytes"],
    }


# --------------------------------------------------------------------------- #
# Проверка путей и перепривязка корня
# --------------------------------------------------------------------------- #

def tracker_outside_paths(session: Session, root: str | Path) -> list[dict[str, Any]]:
    root_path = Path(root).expanduser().resolve(strict=False)
    violations: list[dict[str, Any]] = []
    chapters = session.scalars(select(Chapter).where(Chapter.raw_path.is_not(None))).all()
    for chapter in chapters:
        if chapter.raw_path and not is_within(chapter.raw_path, root_path):
            violations.append(
                {
                    "table": "chapters",
                    "id": chapter.id,
                    "field": "raw_path",
                    "path": chapter.raw_path,
                    "reason": f"Путь вне библиотеки {root_path}",
                }
            )
    return violations


def assert_paths_within_library(session: Session, root: str | Path) -> None:
    violations = tracker_outside_paths(session, root)
    if violations:
        first = violations[0]
        raise LibraryError(
            f"Найдено путей вне библиотеки: {len(violations)} (например, глава {first['id']}: {first['path']})"
        )


def _rebase_path(value: str | None, old_root: Path, new_root: Path) -> tuple[str | None, bool]:
    if not value:
        return value, False
    raw = str(value)
    try:
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            return value, False
        if not is_within(candidate, old_root):
            return value, False
        rel = candidate.resolve(strict=False).relative_to(old_root.resolve(strict=False))
        rebased = new_root / rel
        return str(rebased), True
    except (ValueError, OSError):
        return value, False


def _move_tree_conflicts(src: Path, dst: Path) -> list[Path]:
    if not dst.exists():
        return []
    if src.is_dir() and dst.is_dir():
        conflicts: list[Path] = []
        try:
            children = list(src.iterdir())
        except OSError:
            return [dst]
        for child in children:
            conflicts.extend(_move_tree_conflicts(child, dst / child.name))
        return conflicts
    return [dst]


def _move_tree_merge(src: Path, dst: Path) -> None:
    if not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(_fs(src), _fs(dst))
        return
    if src.is_dir() and dst.is_dir():
        for child in list(src.iterdir()):
            _move_tree_merge(child, dst / child.name)
        try:
            src.rmdir()
        except OSError:
            pass
        return
    raise LibraryError(f"Не удалось переместить {src}: путь назначения уже занят ({dst})")


def relocate_library_root(
    session: Session,
    config: Config,
    new_root: str | Path,
    *,
    move_contents: bool = True,
) -> dict[str, Any]:
    """Меняет корень библиотеки и переносит туда текущие проекты вместе с файлами.

    После переноса переписывает абсолютные пути в БД (главы, тома,
    переводческие тайтлы/главы/страницы) и обновляет путь в настройках.
    """
    old_root = resolve_library_root(session, config)
    candidate = Path(str(new_root)).expanduser()
    if not candidate.is_absolute():
        candidate = Path(config.base_dir) / candidate
    new_norm = candidate.resolve(strict=False)
    if _norm_key(old_root) == _norm_key(new_norm):
        row = session.get(AppSetting, "library_root")
        if row is None:
            session.add(AppSetting(key="library_root", value=str(new_norm)))
        else:
            row.value = str(new_norm)
        session.flush()
        return {
            "moved": False,
            "old_root": str(old_root),
            "new_root": str(new_norm),
            "moved_files": 0,
            "moved_bytes": 0,
            "tracker_chapters": 0,
            "tracker_volumes": 0,
            "translator_titles": 0,
            "translator_chapters": 0,
            "translator_pages": 0,
        }
    if is_within(new_norm, old_root) or is_within(old_root, new_norm):
        raise LibraryError(
            "Новая папка библиотеки не должна находиться внутри старой или содержать её."
        )
    new_norm.mkdir(parents=True, exist_ok=True)
    moved_files = 0
    moved_bytes = 0
    if move_contents and old_root.is_dir():
        stats = tree_stats(old_root)
        moved_files = int(stats["files"])
        moved_bytes = int(stats["bytes"])
        existing_children = [p for p in old_root.iterdir()]
        conflicts: list[Path] = []
        for child in existing_children:
            conflicts.extend(_move_tree_conflicts(child, new_norm / child.name))
        if conflicts:
            sample = ", ".join(str(p) for p in conflicts[:3])
            raise LibraryError(
                f"В новой папке библиотеки уже есть файлы с совпадающими именами: {sample}"
            )
        for child in existing_children:
            _move_tree_merge(child, new_norm / child.name)
        try:
            if old_root.is_dir() and not any(old_root.iterdir()):
                old_root.rmdir()
        except OSError:
            pass
    library_root_dir(new_norm)

    tracker_chapters = 0
    for chapter in session.scalars(select(Chapter).where(Chapter.raw_path.is_not(None))).all():
        new_value, changed = _rebase_path(chapter.raw_path, old_root, new_norm)
        if changed:
            chapter.raw_path = new_value
            tracker_chapters += 1
    tracker_volumes = 0
    try:
        from scanlate.tracker.models import Volume

        for volume in session.scalars(select(Volume).where(Volume.folder_path.is_not(None))).all():
            new_value, changed = _rebase_path(volume.folder_path, old_root, new_norm)
            if changed:
                volume.folder_path = new_value
                tracker_volumes += 1
    except Exception:
        pass
    translator_titles = 0
    translator_chapters = 0
    translator_pages = 0
    try:
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter, TranslatorTitle

        for title in session.scalars(select(TranslatorTitle)).all():
            new_value, changed = _rebase_path(title.folder_path, old_root, new_norm)
            if changed:
                title.folder_path = new_value
                translator_titles += 1
        for tch in session.scalars(select(TranslatorChapter)).all():
            new_value, changed = _rebase_path(tch.folder_path, old_root, new_norm)
            if changed:
                tch.folder_path = new_value
                translator_chapters += 1
        for page in session.scalars(select(TranslatorPage)).all():
            file_new, ch1 = _rebase_path(page.file_path, old_root, new_norm)
            clean_new, ch2 = _rebase_path(page.clean_path, old_root, new_norm)
            if ch1:
                page.file_path = file_new
            if ch2:
                page.clean_path = clean_new
            if ch1 or ch2:
                translator_pages += 1
    except Exception:
        pass
    row = session.get(AppSetting, "library_root")
    if row is None:
        session.add(AppSetting(key="library_root", value=str(new_norm)))
    else:
        row.value = str(new_norm)
    session.flush()

    # В sidecar-файлах есть абсолютные пути к clean/translated — обновляем их.
    try:
        moved_index = scan_library(new_norm)
        for _sdir, cdir in moved_index.chapter_dirs:
            if (cdir / "chapter.json").is_file():
                refresh_chapter_sidecar_file(cdir, new_norm)
        try:
            from .volumes import refresh_volume_sidecar_file

            for sdir in moved_index.series_dirs:
                vroot = sdir / "volumes"
                if not vroot.is_dir():
                    continue
                for vdir in vroot.iterdir():
                    if vdir.is_dir() and (vdir / "volume.json").is_file():
                        refresh_volume_sidecar_file(vdir, new_norm)
        except Exception:
            pass
    except Exception:
        pass
    return {
        "moved": True,
        "old_root": str(old_root),
        "new_root": str(new_norm),
        "moved_files": moved_files,
        "moved_bytes": moved_bytes,
        "tracker_chapters": tracker_chapters,
        "tracker_volumes": tracker_volumes,
        "translator_titles": translator_titles,
        "translator_chapters": translator_chapters,
        "translator_pages": translator_pages,
    }


def rebind_library_root(
    db_path: str | Path,
    old_root: str | Path,
    new_root: str | Path,
    *,
    apply: bool = False,
) -> dict[str, Any]:
    """Перепривязать корень библиотеки: заменить префикс путей в единой БД.

    Операция офлайн (при остановленных приложениях). По умолчанию dry-run.
    Все таблицы (трекер и переводчик) живут в одном `data/scanlate.db`,
    поэтому обновление выполняется в одной транзакции без ATTACH.
    """
    db_file = Path(db_path).resolve()
    if not db_file.is_file():
        raise LibraryError(f"Единая БД не найдена: {db_file}")
    old_norm = Path(old_root).expanduser().resolve(strict=False)
    new_norm = Path(new_root).expanduser().resolve(strict=False)
    if _norm_key(old_norm) == _norm_key(new_norm):
        return {
            "applied": False,
            "old_root": str(old_norm),
            "new_root": str(new_norm),
            "tracker_chapters": 0,
            "translator_titles": 0,
            "translator_chapters": 0,
            "translator_pages": 0,
            "settings": 0,
        }
    if apply and not new_norm.is_dir():
        raise LibraryError(f"Новый корень библиотеки не существует: {new_norm}")
    con = sqlite3.connect(str(db_file))
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("BEGIN IMMEDIATE")
        stats = {
            "tracker_chapters": 0,
            "translator_titles": 0,
            "translator_chapters": 0,
            "translator_pages": 0,
            "settings": 0,
        }
        tracker_updates: list[tuple[str, int]] = []
        for row in con.execute("SELECT id, raw_path FROM chapters WHERE raw_path IS NOT NULL").fetchall():
            new_value, changed = _rebase_path(row["raw_path"], old_norm, new_norm)
            if changed:
                tracker_updates.append((str(new_value), int(row["id"])))
        setting_updates: list[tuple[str, str]] = []
        try:
            for row in con.execute("SELECT key, value FROM settings").fetchall():
                if row["key"] == "library_root":
                    new_value, changed = _rebase_path(row["value"], old_norm, new_norm)
                    if not changed and row["value"] and _norm_key(row["value"]) == _norm_key(old_norm):
                        new_value, changed = str(new_norm), True
                    if changed:
                        setting_updates.append((str(new_value), row["key"]))
        except sqlite3.OperationalError:
            pass
        translator_titles: list[tuple[str, int]] = []
        translator_chapters: list[tuple[str, int]] = []
        translator_pages: list[tuple[str | None, str | None, int]] = []
        for row in con.execute("SELECT id, folder_path FROM translator_titles").fetchall():
            new_value, changed = _rebase_path(row["folder_path"], old_norm, new_norm)
            if changed:
                translator_titles.append((str(new_value), int(row["id"])))
        for row in con.execute("SELECT id, folder_path FROM translator_chapters").fetchall():
            new_value, changed = _rebase_path(row["folder_path"], old_norm, new_norm)
            if changed:
                translator_chapters.append((str(new_value), int(row["id"])))
        try:
            tracker_volumes: list[tuple[str, int]] = []
            for row in con.execute("SELECT id, folder_path FROM volumes WHERE folder_path IS NOT NULL").fetchall():
                new_value, changed = _rebase_path(row["folder_path"], old_norm, new_norm)
                if changed:
                    tracker_volumes.append((str(new_value), int(row["id"])))
            if apply and tracker_volumes:
                con.executemany("UPDATE volumes SET folder_path=? WHERE id=?", tracker_volumes)
        except sqlite3.OperationalError:
            pass
        for row in con.execute("SELECT id, file_path, clean_path FROM pages").fetchall():
            file_new, ch1 = _rebase_path(row["file_path"], old_norm, new_norm)
            clean_new, ch2 = _rebase_path(row["clean_path"], old_norm, new_norm)
            if ch1 or ch2:
                translator_pages.append((file_new, clean_new, int(row["id"])))
        stats["tracker_chapters"] = len(tracker_updates)
        stats["settings"] = len(setting_updates)
        stats["translator_titles"] = len(translator_titles)
        stats["translator_chapters"] = len(translator_chapters)
        stats["translator_pages"] = len(translator_pages)
        if apply:
            con.executemany("UPDATE chapters SET raw_path=? WHERE id=?", tracker_updates)
            con.executemany("UPDATE settings SET value=? WHERE key=?", setting_updates)
            con.executemany("UPDATE translator_titles SET folder_path=? WHERE id=?", translator_titles)
            con.executemany("UPDATE translator_chapters SET folder_path=? WHERE id=?", translator_chapters)
            con.executemany(
                "UPDATE pages SET file_path=?, clean_path=? WHERE id=?", translator_pages
            )
            con.execute("COMMIT")
        else:
            con.execute("ROLLBACK")
        return {
            "applied": bool(apply),
            "old_root": str(old_norm),
            "new_root": str(new_norm),
            **stats,
        }
    finally:
        con.close()


class _SessionConnAdapter:
    """Адаптер SQLAlchemy-сессии под sqlite-подобный conn.execute(query).fetchall()."""

    def __init__(self, session: Session):
        self._session = session

    def execute(self, query: str):
        return self._session.execute(text(query))


def translator_outside_paths(session: Session, root: str | Path) -> list[dict[str, Any]]:
    from .translation import translator_path_violations

    return translator_path_violations(_SessionConnAdapter(session), root)


def verify_library_paths(session: Session, root: str | Path) -> dict[str, Any]:
    violations = tracker_outside_paths(session, root) + translator_outside_paths(session, root)
    return {"ok": not violations, "violations": violations}
