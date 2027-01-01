#!/usr/bin/env python3
"""Миграция библиотеки Manga Translator / Manga Tracker в единую структуру на HDD.

Режимы:
  * --dry-run (по умолчанию) — аудит и план, без изменений данных и библиотеки.
  * --apply — бэкап БД/конфигов, схема, перенос файлов, обновление БД, sidecar, проверка.
  * --rollback <backup_dir> — восстановление БД из бэкапа и обратные перемещения по журналу.

Скрипт запускается офлайн, при остановленных приложениях. Использует только стандартную
библиотеку Python (Alembic нужен только для --apply схемы трекера).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TRACKER_DB = PROJECT_ROOT / "data" / "tracker.db"
DEFAULT_TRANSLATOR_DB = PROJECT_ROOT / "data" / "translator" / "manga_db.sqlite"
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_BACKUP_BASE = DEFAULT_DATA_DIR / "backups"

UID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "manga-library-migration-v1")

# Соответствие тайтлов переводчика и трекера по умолчанию пустое:
# для старой БД его нужно передать файлом через --map-overrides.
TITLE_MAP: dict[int, int | None] = {}

STAGES = ("raw", "retouch", "upscale", "translation", "final")
IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".webp", ".avif", ".bmp", ".tif", ".tiff", ".gif", ".jfif",
}

CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
FULLWIDTH = {ord("０") + i: ord("0") + i for i in range(10)}
FULLWIDTH.update({
    ord("．"): ".", ord("－"): "-", ord("（"): "(", ord("）"): ")",
    ord("　"): " ", ord("ｖ"): "v", ord("Ｖ"): "V",
})

CYRILLIC_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
    "і": "i", "ї": "yi", "є": "ye", "ґ": "g",
}


class MigrationError(RuntimeError):
    """Ошибка предусловия/применения миграции."""


# ---------------------------------------------------------------------------
# Общие утилиты путей, JSON, UID, slug
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def now_sql() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")


def long_path(path: str | Path) -> str:
    """Абсолютный путь с префиксом \\\\?\\ на Windows для длинных путей."""
    s = os.path.abspath(str(path))
    if os.name != "nt":
        return s
    if s.startswith("\\\\?\\"):
        return s
    if s.startswith("\\\\"):
        return "\\\\?\\UNC\\" + s[2:]
    return "\\\\?\\" + s


def short_path(path: str) -> str:
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def p_exists(path: str | Path) -> bool:
    return os.path.exists(long_path(path))


def p_isdir(path: str | Path) -> bool:
    return os.path.isdir(long_path(path))


def p_isfile(path: str | Path) -> bool:
    return os.path.isfile(long_path(path))


def p_makedirs(path: str | Path) -> None:
    if not p_isdir(path):
        os.makedirs(long_path(path), exist_ok=True)


def p_stat(path: str | Path) -> os.stat_result:
    return os.stat(long_path(path))


def p_rmdir_if_empty(path: str | Path) -> bool:
    lp = long_path(path)
    if not os.path.isdir(lp):
        return False
    try:
        if os.listdir(lp):
            return False
        os.rmdir(lp)
        return True
    except OSError:
        return False


def norm_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def is_within(child: str | Path, root: str | Path) -> bool:
    """Строгая проверка, что путь child находится внутри root (или равен ему)."""
    c = norm_key(child)
    r = norm_key(root)
    try:
        return os.path.commonpath([c, r]) == r
    except ValueError:
        return False


def path_rel(child: str | Path, root: str | Path) -> str:
    return os.path.relpath(os.path.abspath(str(child)), os.path.abspath(str(root)))


def drive_of(path: str | Path) -> str:
    return os.path.splitdrive(os.path.abspath(str(path)))[0].lower()


def is_ancestor_or_same(child: str | Path, parent: str | Path) -> bool:
    """True, если child == parent или лежит внутри parent."""
    return is_within(child, parent)


def read_json(path: str | Path) -> Any:
    with open(long_path(path), "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str | Path, data: Any, tmp_dir: str | Path | None = None) -> None:
    """Запись JSON; при указании tmp_dir — атомарно через временный файл на том же томе."""
    text = json.dumps(data, ensure_ascii=False, indent=2, default=str) + "\n"
    if tmp_dir is not None:
        p_makedirs(tmp_dir)
        tmp = os.path.join(str(tmp_dir), f".sidecar-{uuid.uuid4().hex}.tmp")
        with open(long_path(tmp), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        p_makedirs(os.path.dirname(os.path.abspath(str(path))))
        os.replace(long_path(tmp), long_path(path))
    else:
        os.makedirs(os.path.dirname(os.path.abspath(str(path))), exist_ok=True)
        with open(long_path(path), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(long_path(path), "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def make_uid(kind: str, ident: Any) -> str:
    return str(uuid.uuid5(UID_NAMESPACE, f"{kind}:{ident}"))


def uid12(uid: str) -> str:
    return uuid.UUID(uid).hex[:12]


def slugify_ascii(text: str, fallback: str = "series", max_len: int = 48) -> str:
    out: list[str] = []
    for ch in str(text).lower():
        if ch in CYRILLIC_TRANSLIT:
            out.append(CYRILLIC_TRANSLIT[ch])
        elif ch.isascii() and ch.isalnum():
            out.append(ch)
        else:
            out.append("-")
    slug = re.sub(r"-+", "-", "".join(out)).strip("-")
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or fallback


def chapter_slug(number: Decimal | None) -> str:
    if number is None:
        return "special"
    s = format(number.normalize(), "f")
    if "." in s:
        int_part, frac_part = s.split(".", 1)
        frac_part = frac_part.rstrip("0") or "0"
        return f"ch{int(int_part):03d}_{frac_part}"
    return f"ch{int(s):03d}"


def decimal_to_str(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return format(value.normalize(), "f") if value != 0 else "0"


def json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return decimal_to_str(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


def normalize_number_key(value: Decimal | float | None) -> str | None:
    if value is None:
        return None
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation:
        return None
    if dec == 0:
        return "0"
    return str(dec.normalize())


# ---------------------------------------------------------------------------
# Файловые операции
# ---------------------------------------------------------------------------

def scan_tree(root: str | Path) -> list[dict[str, Any]]:
    """Рекурсивный список файлов (относительный путь, размер, mtime, абсолютный путь)."""
    if not p_isdir(root):
        return []
    root_long = long_path(root)
    result: list[dict[str, Any]] = []
    stack: list[tuple[str, str]] = [(root_long, "")]
    while stack:
        cur_long, rel_dir = stack.pop()
        try:
            entries = list(os.scandir(cur_long))
        except FileNotFoundError:
            continue
        except OSError:
            continue
        entries.sort(key=lambda e: e.name)
        for entry in entries:
            rel = entry.name if not rel_dir else os.path.join(rel_dir, entry.name)
            full_long = os.path.join(cur_long, entry.name)
            try:
                if entry.is_dir(follow_symlinks=False):
                    stack.append((full_long, rel))
                elif entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    result.append({
                        "rel": rel,
                        "size": st.st_size,
                        "mtime_ns": st.st_mtime_ns,
                        "abs": short_path(full_long),
                    })
            except OSError:
                continue
    result.sort(key=lambda x: x["rel"].lower())
    return result


def scan_dirs(root: str | Path) -> list[str]:
    """Относительные пути всех каталогов под root."""
    if not p_isdir(root):
        return []
    root_long = long_path(root)
    result: list[str] = []
    stack: list[tuple[str, str]] = [(root_long, "")]
    while stack:
        cur_long, rel_dir = stack.pop()
        try:
            entries = list(os.scandir(cur_long))
        except OSError:
            continue
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                rel = entry.name if not rel_dir else os.path.join(rel_dir, entry.name)
                result.append(rel)
                stack.append((os.path.join(cur_long, entry.name), rel))
    result.sort(key=str.lower)
    return result


def summarize_path(path: str | Path) -> dict[str, Any]:
    """Сводка по файлу или каталогу (для неучтённых/лишних элементов)."""
    if p_isfile(path):
        st = p_stat(path)
        return {"kind": "file", "files": 1, "bytes": st.st_size}
    if p_isdir(path):
        files = scan_tree(path)
        return {"kind": "dir", "files": len(files), "bytes": sum(f["size"] for f in files)}
    return {"kind": "missing", "files": 0, "bytes": 0}


def move_file(src: str | Path, dst: str | Path, allow_copy_fallback: bool = True) -> str:
    """Перемещение файла. В пределах тома — атомарный rename, иначе copy+verify+delete."""
    src_s, dst_s = os.path.abspath(str(src)), os.path.abspath(str(dst))
    if p_exists(dst_s):
        raise MigrationError(f"Целевой файл уже существует: {dst_s}")
    p_makedirs(os.path.dirname(dst_s))
    same = drive_of(src_s) == drive_of(dst_s)
    if same or not allow_copy_fallback:
        os.replace(long_path(src_s), long_path(dst_s))
        return "rename"
    shutil.copy2(long_path(src_s), long_path(dst_s))
    src_size = p_stat(src_s).st_size
    dst_size = p_stat(dst_s).st_size if p_exists(dst_s) else -1
    if src_size != dst_size:
        try:
            os.remove(long_path(dst_s))
        except OSError:
            pass
        raise MigrationError(f"Размер копии не совпал: {src_s} -> {dst_s}")
    os.remove(long_path(src_s))
    return "copy+delete"


def connect_ro(db_path: str | Path) -> sqlite3.Connection:
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def connect_rw(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 30000")
    return conn


def table_columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]


def table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


# ---------------------------------------------------------------------------
# Разбор номеров глав
# ---------------------------------------------------------------------------

def parse_chapter_number(raw: str | None) -> dict[str, Any]:
    """Извлекает номер главы и признаки неоднозначности.

    Возвращает: number (Decimal|None), ambiguous (bool), reason, note.
    Особые случаи (спецглавы, тома, 1-1, твиттер, экстра, 宣伝話 и т.п.)
    помечаются ambiguous=True и требуют ручного подтверждения.
    """
    s = str(raw or "").translate(FULLWIDTH).strip()
    reason: str | None = None
    note: str | None = None

    m = re.search(r"твиттер|экстра|宣伝話|おまけ|omake|後日談", s, re.I)
    if m:
        reason, note = "special_marker", m.group(0)
    if re.match(r"(?i)^v\d+(?:\s|$)", s):
        reason, note = "volume", s
    if re.match(r"^\d+-\d", s) or re.match(r"^\d+-omake", s, re.I):
        reason, note = "volume_chapter", s
    if re.match(r"^\d+\s*\(\d+\)\s*$", s):
        reason, note = "suspicious_parenthetical", s

    base: Decimal | None = None
    m = re.search(r"第\s*(\d+(?:\.\d+)?)\s*話", s)
    if m:
        base = Decimal(m.group(1))
    if base is None:
        m = re.search(r"(\d+(?:\.\d+)?)\s*話", s)
        if m:
            base = Decimal(m.group(1))
    if base is None:
        m = re.match(r"(?i)^ch\s*(\d+(?:\.\d+)?)\b", s)
        if m:
            base = Decimal(m.group(1))
    if base is None:
        m = re.match(r"^(\d+(?:\.\d+)?)(?:\s*\(\d+\))?$", s)
        if m:
            base = Decimal(m.group(1))
    if base is not None:
        # Кружок считается частью главы только сразу после «話»/«章»/«回»:
        # в названиях вроде «第123話 ベルクローゼとモニカ②» он относится к сюжету.
        cm = re.search(r"[話话章回]\s*([" + CIRCLED + "])", s)
        if cm:
            idx = CIRCLED.index(cm.group(1)) + 1
            if base == base.to_integral_value():
                base = Decimal(f"{int(base)}.{idx:02d}")

    if base is None and not reason:
        reason, note = "unparsed", s
    return {
        "number": base,
        "ambiguous": reason is not None,
        "reason": reason,
        "note": note,
    }


# ---------------------------------------------------------------------------
# Загрузка БД
# ---------------------------------------------------------------------------

def load_translator(db_path: Path) -> dict[str, Any]:
    conn = connect_ro(db_path)
    try:
        tcols = set(table_columns(conn, "titles"))
        ccols = set(table_columns(conn, "chapters"))
        titles_sql = (
            "SELECT id, name, folder_path, description, "
            + ("uid" if "uid" in tcols else "NULL AS uid")
            + " FROM titles ORDER BY id"
        )
        chapters_sql = (
            "SELECT id, title_id, volume_number, chapter_number, folder_path, "
            + ("uid" if "uid" in ccols else "NULL AS uid")
            + " FROM chapters ORDER BY id"
        )
        titles = [dict(r) for r in conn.execute(titles_sql)]
        chapters = [dict(r) for r in conn.execute(chapters_sql)]
        pages = [dict(r) for r in conn.execute(
            "SELECT id, chapter_id, page_number, file_path, clean_path, status FROM pages ORDER BY id"
        )]
        counts = {
            "titles": conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0],
            "chapters": conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "pages": conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
            "text_blocks": conn.execute("SELECT COUNT(*) FROM text_blocks").fetchone()[0],
            "glossary": conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0],
        }
        statuses = {
            r["status"]: r["n"]
            for r in conn.execute("SELECT status, COUNT(*) AS n FROM pages GROUP BY status")
        }
        return {
            "titles": titles,
            "chapters": chapters,
            "pages": pages,
            "counts": counts,
            "statuses": statuses,
            "has_uid_titles": "uid" in tcols,
            "has_uid_chapters": "uid" in ccols,
        }
    finally:
        conn.close()


def load_tracker(db_path: Path) -> dict[str, Any]:
    conn = connect_ro(db_path)
    try:
        scols = set(table_columns(conn, "series"))
        ccols = set(table_columns(conn, "chapters"))
        if "uid" not in scols:
            series_sql = "SELECT *, NULL AS uid FROM series ORDER BY id"
        else:
            series_sql = "SELECT * FROM series ORDER BY id"
        if "uid" not in ccols:
            chapters_sql = "SELECT *, NULL AS uid FROM chapters ORDER BY id"
        else:
            chapters_sql = "SELECT * FROM chapters ORDER BY id"
        series = [dict(r) for r in conn.execute(series_sql)]
        chapters = [dict(r) for r in conn.execute(chapters_sql)]
        counts = {
            "series": conn.execute("SELECT COUNT(*) FROM series").fetchone()[0],
            "chapters": conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
            "jobs": conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0],
            "check_runs": conn.execute("SELECT COUNT(*) FROM check_runs").fetchone()[0],
        }
        extra_counts = {}
        for table in ("series_links", "chapter_links", "stage_states"):
            if table_exists(conn, table):
                extra_counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        has_links = table_exists(conn, "series_links") and table_exists(conn, "chapter_links")
        series_links = []
        chapter_links = []
        if has_links:
            series_links = [dict(r) for r in conn.execute("SELECT * FROM series_links ORDER BY series_uid")]
            chapter_links = [dict(r) for r in conn.execute("SELECT * FROM chapter_links ORDER BY chapter_uid")]
        return {
            "series": series,
            "chapters": chapters,
            "counts": counts,
            "extra_counts": extra_counts,
            "series_links": series_links,
            "chapter_links": chapter_links,
            "has_uid_series": "uid" in scols,
            "has_uid_chapters": "uid" in ccols,
            "has_links": has_links,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Overrides
# ---------------------------------------------------------------------------

def load_overrides(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    data = read_json(path)
    if not isinstance(data, dict):
        raise MigrationError("Файл --map-overrides должен содержать JSON-объект")
    data.setdefault("titles", {})
    data.setdefault("chapters", {})
    data.setdefault("raw", {})
    return data


def parse_title_override(value: Any) -> int | None:
    """None — создать новую серию; int — привязать к существующей серии трекера."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise MigrationError("Некорректное переопределение тайтла")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lower() in ("create", "new", "none", ""):
        return None
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    if isinstance(value, dict):
        if "tracker_series_id" in value:
            v = value["tracker_series_id"]
            return None if v is None else int(v)
        if value.get("action") in ("create", "new", "create_new") or value.get("create"):
            return None
        if "action" in value and value["action"] in ("link", "link_existing"):
            raise MigrationError("Для link нужен tracker_series_id")
    raise MigrationError(f"Некорректное переопределение тайтла: {value!r}")


def parse_chapter_override(value: Any) -> dict[str, Any]:
    """Возвращает {'action': 'link'|'create', ...}."""
    if isinstance(value, int):
        return {"action": "link", "tracker_chapter_id": value}
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return {"action": "link", "tracker_chapter_id": int(value.strip())}
    if isinstance(value, dict):
        action = value.get("action")
        if action is None:
            if "tracker_chapter_id" in value:
                return {"action": "link", "tracker_chapter_id": int(value["tracker_chapter_id"])}
            if value.get("create") or "number" in value or "label" in value or "kind" in value:
                action = "create"
        if action in ("link", "link_existing"):
            if "tracker_chapter_id" not in value or value["tracker_chapter_id"] is None:
                raise MigrationError("Для link нужен tracker_chapter_id")
            return {"action": "link", "tracker_chapter_id": int(value["tracker_chapter_id"])}
        if action in ("create", "new", "create_new"):
            out: dict[str, Any] = {"action": "create"}
            for key in ("number", "label", "kind"):
                if key in value and value[key] is not None:
                    out[key] = value[key]
            return out
        if action is None and not any(k in value for k in ("number", "label", "kind")):
            return {"action": None}
    raise MigrationError(f"Некорректное переопределение главы: {value!r}")


def parse_raw_override(value: Any) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    if isinstance(value, dict) and value.get("tracker_chapter_id") is not None:
        return int(value["tracker_chapter_id"])
    raise MigrationError(f"Некорректное переопределение raw: {value!r}")


# ---------------------------------------------------------------------------
# Аудит и план
# ---------------------------------------------------------------------------

def scan_chapter_owned_files(
    folder: str | Path,
    nested_norm_dirs: set[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Файлы главы (без вложенных папок других глав) и список пустых/всех каталогов."""
    if not p_isdir(folder):
        return [], []
    folder_long = long_path(folder)
    files: list[dict[str, Any]] = []
    dirs: list[str] = []
    stack: list[tuple[str, str]] = [(folder_long, "")]
    while stack:
        cur_long, rel_dir = stack.pop()
        try:
            entries = list(os.scandir(cur_long))
        except OSError:
            continue
        entries.sort(key=lambda e: e.name)
        for entry in entries:
            rel = entry.name if not rel_dir else os.path.join(rel_dir, entry.name)
            full_long = os.path.join(cur_long, entry.name)
            try:
                if entry.is_dir(follow_symlinks=False):
                    if norm_key(short_path(full_long)) in nested_norm_dirs:
                        continue
                    dirs.append(rel)
                    stack.append((full_long, rel))
                elif entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    files.append({
                        "rel": rel,
                        "size": st.st_size,
                        "mtime_ns": st.st_mtime_ns,
                        "abs": short_path(full_long),
                    })
            except OSError:
                continue
    files.sort(key=lambda x: x["rel"].lower())
    dirs.sort(key=str.lower)
    return files, dirs


def build_plan(args: argparse.Namespace, backup_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    library_root = Path(os.path.abspath(str(args.library_root)))
    source_base = None
    tracker_db = Path(args.tracker_db).resolve()
    translator_db = Path(args.translator_db).resolve()
    data_dir = default_data_dir()
    raw_root = data_dir / "raw"
    timestamp = now_iso()
    hash_enabled = bool(args.hash)
    skip_tracker = bool(args.skip_tracker)
    overrides = load_overrides(args.map_overrides)

    tr = load_translator(translator_db)
    tk = load_tracker(tracker_db)
    conflicts: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    # --- базовые UID ------------------------------------------------------
    title_uid_by_tid: dict[int, str] = {}
    for t in tr["titles"]:
        existing = (t.get("uid") or "").strip() if tr["has_uid_titles"] else ""
        title_uid_by_tid[t["id"]] = existing or make_uid("translator-title", t["id"])
    chapter_uid_by_tcid: dict[int, str] = {}
    for ch in tr["chapters"]:
        existing = (ch.get("uid") or "").strip() if tr["has_uid_chapters"] else ""
        chapter_uid_by_tcid[ch["id"]] = existing or make_uid("translator-chapter", ch["id"])

    # Проверка уникальности 12-hex префиксов и полных UID
    seen_uid: dict[str, str] = {}
    for label, uid in ([("title", u) for u in title_uid_by_tid.values()]
                       + [("chapter", u) for u in chapter_uid_by_tcid.values()]):
        if uid in seen_uid:
            conflicts.append({"type": "duplicate_uid", "uid": uid, "labels": [seen_uid[uid], label]})
        seen_uid[uid] = label
    seen_prefix: dict[str, str] = {}
    for uid in list(title_uid_by_tid.values()) + list(chapter_uid_by_tcid.values()):
        pref = uid12(uid)
        if pref in seen_prefix and seen_prefix[pref] != uid:
            conflicts.append({"type": "duplicate_uid_prefix", "prefix": pref, "uids": [seen_prefix[pref], uid]})
        seen_prefix[pref] = uid

    titles_by_id = {t["id"]: t for t in tr["titles"]}
    chapters_by_id = {ch["id"]: ch for ch in tr["chapters"]}
    tracker_series_by_id = {s["id"]: s for s in tk["series"]}
    tracker_chapters_by_id = {c["id"]: c for c in tk["chapters"]}

    # --- соответствие тайтлов ---------------------------------------------
    title_overrides = overrides.get("titles", {}) or {}
    mapped_tracker_ids: dict[int, int] = {}
    title_entries: list[dict[str, Any]] = []
    title_entry_by_tid: dict[int, dict[str, Any]] = {}

    # Существующие связи (повторный запуск после применения) имеют приоритет над таблицей по умолчанию
    existing_series_link_by_tid = {
        int(link["translator_title_id"]): link for link in tk.get("series_links", [])
    }
    existing_chapter_link_by_tcid = {
        int(link["translator_chapter_id"]): link for link in tk.get("chapter_links", [])
    }

    # Библиотека может уже существовать (повторный запуск после применения)
    library_series_root = library_root / "series"

    for t in sorted(tr["titles"], key=lambda x: x["id"]):
        tid = t["id"]
        key = str(tid)
        raw_map_val: Any = title_overrides.get(key, "__DEFAULT__")
        if raw_map_val == "__DEFAULT__":
            if tid in existing_series_link_by_tid:
                target_series_id = int(existing_series_link_by_tid[tid]["tracker_series_id"])
            elif tid not in TITLE_MAP:
                conflicts.append({"type": "title_not_in_map", "translator_title_id": tid, "name": t["name"]})
                target_series_id = None
            else:
                target_series_id = TITLE_MAP[tid]
        else:
            try:
                target_series_id = parse_title_override(raw_map_val)
            except MigrationError as exc:
                conflicts.append({"type": "bad_title_override", "translator_title_id": tid, "error": str(exc)})
                target_series_id = None

        action = "create_new" if target_series_id is None else "link_existing"
        if target_series_id is not None:
            if target_series_id not in tracker_series_by_id:
                conflicts.append({
                    "type": "tracker_series_missing",
                    "translator_title_id": tid, "tracker_series_id": target_series_id,
                })
            if target_series_id in mapped_tracker_ids:
                conflicts.append({
                    "type": "duplicate_title_mapping",
                    "tracker_series_id": target_series_id,
                    "translator_title_ids": [mapped_tracker_ids[target_series_id], tid],
                })
            mapped_tracker_ids[target_series_id] = tid

        series_uid = title_uid_by_tid[tid]
        old_folder = Path(os.path.abspath(t["folder_path"]))
        already_migrated_title = is_within(old_folder, library_root)
        if already_migrated_title:
            new_folder = old_folder
            slug = new_folder.name.split("_", 2)[-1] if new_folder.name.startswith("s_") else new_folder.name
        else:
            slug = slugify_ascii(t["name"], fallback=f"title-{tid}")
            new_folder = library_series_root / f"s_{uid12(series_uid)}_{slug}"
        entry = {
            "translator_title_id": tid,
            "name": t["name"],
            "tracker_series_id": target_series_id,
            "tracker_series_action": action,
            "series_uid": series_uid,
            "slug": slug,
            "old_folder": str(old_folder),
            "new_folder": str(new_folder),
            "already_migrated": already_migrated_title,
            "exists_old_folder": p_isdir(old_folder),
        }
        title_entries.append(entry)
        title_entry_by_tid[tid] = entry

    # UID существующих серий трекера и несопоставленные серии
    mapped_tid_by_sid = {sid: tid for sid, tid in mapped_tracker_ids.items()}
    tracker_series_uid: dict[int, str] = {}
    tracker_series_uid_sources: dict[int, str | None] = {}
    for s in sorted(tk["series"], key=lambda x: x["id"]):
        sid = s["id"]
        existing = (s.get("uid") or "").strip() if tk["has_uid_series"] else ""
        if sid in mapped_tid_by_sid and sid in tracker_series_by_id:
            uid = title_uid_by_tid[mapped_tid_by_sid[sid]]
            if existing and existing != uid:
                conflicts.append({
                    "type": "tracker_series_uid_conflict",
                    "tracker_series_id": sid, "existing_uid": existing, "expected_uid": uid,
                })
        else:
            uid = existing or make_uid("tracker-series", sid)
            if existing and existing != uid:
                conflicts.append({
                    "type": "tracker_series_uid_conflict",
                    "tracker_series_id": sid, "existing_uid": existing, "expected_uid": uid,
                })
        tracker_series_uid[sid] = uid
        tracker_series_uid_sources[sid] = existing or None
    for s in tk["series"]:
        sid = s["id"]
        if sid not in mapped_tid_by_sid:
            warnings.append({
                "type": "tracker_series_without_translator_title",
                "tracker_series_id": sid, "title_original": s["title_original"],
            })

    # --- главы переводчика: сопоставление ---------------------------------
    chapter_overrides = overrides.get("chapters", {}) or {}
    # Индекс существующих глав трекера: (series_id, number_key) -> [...]
    tracker_by_number: dict[tuple[int, str], list[dict[str, Any]]] = {}
    for c in tk["chapters"]:
        key = normalize_number_key(c.get("number"))
        if key is not None:
            tracker_by_number.setdefault((c["series_id"], key), []).append(c)

    # Вложенные папки глав (для корректного обхода)
    all_chapter_folders = {
        ch["id"]: os.path.abspath(str(ch["folder_path"])) for ch in tr["chapters"]
    }
    nested_norm_by_chapter: dict[int, set[str]] = {}
    for ch in tr["chapters"]:
        nf = norm_key(all_chapter_folders[ch["id"]])
        nested = {
            norm_key(fp) for other_id, fp in all_chapter_folders.items()
            if other_id != ch["id"] and is_within(fp, all_chapter_folders[ch["id"]])
            and norm_key(fp) != nf
        }
        nested_norm_by_chapter[ch["id"]] = nested

    pages_by_chapter: dict[int, list[dict[str, Any]]] = {}
    for p in tr["pages"]:
        pages_by_chapter.setdefault(p["chapter_id"], []).append(p)

    chapter_entries: list[dict[str, Any]] = []
    chapter_entry_by_tcid: dict[int, dict[str, Any]] = {}
    chapter_entry_by_track_id: dict[int, dict[str, Any]] = {}
    used_tracker_chapters: dict[int, int] = {}
    planned_creates: dict[tuple[int, str, str], dict[str, Any]] = {}
    pending_override_chapters: set[str] = set()
    chapter_move_depth: dict[int, int] = {}

    def add_unresolved(entry: dict[str, Any], reason: str, detail: str = "") -> None:
        unresolved.append({
            "translator_chapter_id": entry.get("translator_chapter_id"),
            "translator_title_id": entry.get("translator_title_id"),
            "tracker_series_id": entry.get("tracker_series_id"),
            "chapter_number_raw": entry.get("chapter_number_raw"),
            "reason": reason,
            "detail": detail,
        })

    # Главы переводчика
    for ch in sorted(tr["chapters"], key=lambda x: (x["title_id"], x["id"])):
        tcid = ch["id"]
        tid = ch["title_id"]
        title_entry = title_entry_by_tid.get(tid)
        if title_entry is None:
            conflicts.append({"type": "chapter_without_title", "translator_chapter_id": tcid, "title_id": tid})
            continue
        raw_num = ch["chapter_number"]
        parsed = parse_chapter_number(raw_num)
        parsed_base: Decimal | None = parsed["number"]
        tracker_series_id = title_entry["tracker_series_id"]
        series_uid = title_entry["series_uid"]
        chapter_uid = chapter_uid_by_tcid[tcid]
        old_folder = Path(os.path.abspath(ch["folder_path"]))
        already_migrated_chapter = is_within(old_folder, library_root)

        override = None
        override_val = chapter_overrides.get(str(tcid), "__ABSENT__")
        if override_val != "__ABSENT__":
            try:
                override = parse_chapter_override(override_val)
            except MigrationError as exc:
                conflicts.append({"type": "bad_chapter_override", "translator_chapter_id": tcid, "error": str(exc)})
            if override is not None and override.get("action") not in ("link", "create"):
                override = None

        action: str | None = None
        tracker_chapter_id: int | None = None
        create_number: Decimal | None = None
        create_kind: str | None = None
        create_label: str | None = None
        unresolved_reason: str | None = None
        old_folder_exists = p_isdir(old_folder)
        existing_ch_link = existing_chapter_link_by_tcid.get(tcid)

        if override is None and existing_ch_link is not None:
            # Уже связана прошлым применением — идемпотентный повтор
            tracker_chapter_id = int(existing_ch_link["tracker_chapter_id"])
            if tracker_chapter_id not in tracker_chapters_by_id:
                conflicts.append({
                    "type": "existing_chapter_link_target_missing",
                    "translator_chapter_id": tcid, "tracker_chapter_id": tracker_chapter_id,
                })
            else:
                if tracker_chapters_by_id[tracker_chapter_id]["series_id"] != tracker_series_id:
                    conflicts.append({
                        "type": "existing_chapter_link_wrong_series",
                        "translator_chapter_id": tcid,
                        "tracker_chapter_id": tracker_chapter_id,
                        "tracker_series_id": tracker_series_id,
                    })
                action = "link"
        elif override is None and not old_folder_exists and not already_migrated_chapter:
            unresolved_reason = "missing_chapter_folder"
        elif override is not None:
            if override["action"] == "link":
                tracker_chapter_id = override["tracker_chapter_id"]
                target = tracker_chapters_by_id.get(tracker_chapter_id)
                if target is None:
                    conflicts.append({
                        "type": "override_tracker_chapter_missing",
                        "translator_chapter_id": tcid, "tracker_chapter_id": tracker_chapter_id,
                    })
                else:
                    if tracker_series_id is not None and target["series_id"] != tracker_series_id:
                        conflicts.append({
                            "type": "override_chapter_wrong_series",
                            "translator_chapter_id": tcid,
                            "tracker_chapter_id": tracker_chapter_id,
                            "expected_series_id": tracker_series_id,
                            "actual_series_id": target["series_id"],
                        })
                    action = "link"
            else:
                action = "create"
                raw_n = override.get("number")
                if raw_n is not None:
                    try:
                        create_number = Decimal(str(raw_n))
                    except InvalidOperation:
                        conflicts.append({
                            "type": "bad_override_number", "translator_chapter_id": tcid, "number": raw_n,
                        })
                        create_number = None
                else:
                    create_number = parsed_base
                create_kind = str(override.get("kind") or ("regular" if create_number is not None else "special"))
                create_label = str(override.get("label") or raw_num)
        else:
            if tracker_series_id is None and title_entry["tracker_series_action"] != "create_new":
                # Тайтл не удалось сопоставить — уже есть конфликт
                unresolved_reason = "title_unmapped"
            elif parsed["ambiguous"]:
                unresolved_reason = parsed["reason"] or "ambiguous"
            elif parsed_base is None:
                unresolved_reason = "unparsed"
            elif tracker_series_id is None:
                action = "create"
                create_number = parsed_base
                create_kind = "regular"
                create_label = raw_num
            else:
                found = tracker_by_number.get((tracker_series_id, normalize_number_key(parsed_base)), [])
                if len(found) == 1:
                    tracker_chapter_id = found[0]["id"]
                    action = "link"
                elif len(found) == 0:
                    action = "create"
                    create_number = parsed_base
                    create_kind = "regular"
                    create_label = raw_num
                else:
                    unresolved_reason = "multiple_tracker_matches"

        if action is not None:
            if action == "link":
                if tracker_chapter_id in used_tracker_chapters:
                    conflicts.append({
                        "type": "multiple_translator_chapters_to_one_tracker",
                        "tracker_chapter_id": tracker_chapter_id,
                        "translator_chapter_ids": [used_tracker_chapters[tracker_chapter_id], tcid],
                    })
                else:
                    used_tracker_chapters[tracker_chapter_id] = tcid
                target_tc = tracker_chapters_by_id.get(tracker_chapter_id or -1)
                if target_tc is not None:
                    target_uid_existing = (target_tc.get("uid") or "").strip() if tk["has_uid_chapters"] else ""
                    if target_uid_existing and target_uid_existing != chapter_uid:
                        conflicts.append({
                            "type": "tracker_chapter_uid_conflict",
                            "tracker_chapter_id": tracker_chapter_id,
                            "existing_uid": target_uid_existing, "expected_uid": chapter_uid,
                        })
            elif action == "create":
                if tracker_series_id is None:
                    series_key = f"title:{tid}"
                else:
                    series_key = f"series:{tracker_series_id}"
                ck = (tid, create_kind or "regular", normalize_number_key(create_number) or "<none>")
                # Несколько спецглав без номера (number IS NULL) допустимы: UNIQUE в SQLite их не конфликтует.
                if create_number is not None:
                    if ck in planned_creates:
                        conflicts.append({
                            "type": "duplicate_created_chapter",
                            "translator_chapter_ids": [planned_creates[ck]["tcid"], tcid],
                            "number": decimal_to_str(create_number), "kind": create_kind,
                        })
                    else:
                        planned_creates[ck] = {"tcid": tcid, "number": create_number, "kind": create_kind}
                if tracker_series_id is not None and create_number is not None:
                    existing_same = tracker_by_number.get((tracker_series_id, normalize_number_key(create_number)), [])
                    existing_same_regular = [x for x in existing_same if x["kind"] == (create_kind or "regular")]
                    if existing_same_regular:
                        conflicts.append({
                            "type": "created_chapter_number_duplicates_existing",
                            "translator_chapter_id": tcid,
                            "tracker_chapter_ids": [x["id"] for x in existing_same_regular],
                            "number": decimal_to_str(create_number),
                        })

        # slug папки главы: читаемый номер (даже если спорный разбор)
        slug_number = parsed_base
        if action == "create" and create_number is not None:
            slug_number = create_number
        elif action == "link" and tracker_chapter_id in tracker_chapters_by_id:
            linked_num = tracker_chapters_by_id[tracker_chapter_id].get("number")
            if linked_num is not None:
                try:
                    slug_number = Decimal(str(linked_num))
                except InvalidOperation:
                    pass
        chap_slug = chapter_slug(slug_number)

        if already_migrated_chapter:
            new_translation_dir = old_folder
            new_chapter_dir = old_folder.parent
        else:
            if title_entry["already_migrated"]:
                series_new_folder = Path(title_entry["new_folder"])
            else:
                series_new_folder = Path(title_entry["new_folder"])
            new_chapter_dir = series_new_folder / "chapters" / f"c_{uid12(chapter_uid)}_{chap_slug}"
            new_translation_dir = new_chapter_dir / "translation"

        entry: dict[str, Any] = {
            "chapter_uid": chapter_uid,
            "series_uid": series_uid,
            "translator_title_id": tid,
            "tracker_series_id": tracker_series_id,
            "translator_chapter_id": tcid,
            "tracker_chapter_id": tracker_chapter_id,
            "tracker_chapter_action": action or ("unresolved" if unresolved_reason else "none"),
            "number": decimal_to_str(create_number if action == "create" else (
                parsed_base if parsed_base is not None else None
            )),
            "kind": create_kind or "regular",
            "label": create_label or raw_num,
            "chapter_number_raw": raw_num,
            "chapter_number_parsed": decimal_to_str(parsed_base),
            "parse_reason": parsed["reason"],
            "parse_note": parsed["note"],
            "slug": chap_slug,
            "old_folder": str(old_folder),
            "new_chapter_dir": str(new_chapter_dir),
            "new_translation_dir": str(new_translation_dir),
            "already_migrated": already_migrated_chapter,
            "missing_translator_folder": not old_folder_exists and not already_migrated_chapter,
            "has_translation": True,
            "page_count": len(pages_by_chapter.get(tcid, [])),
            "bytes": 0,
            "file_count": 0,
            "missing_files": [],
            "warnings": [],
        }
        if unresolved_reason:
            add_unresolved(entry, unresolved_reason, str(parsed.get("note") or raw_num or ""))
        if not old_folder_exists and not already_migrated_chapter:
            entry["warnings"].append("missing_chapter_folder")
            warnings.append({
                "type": "missing_chapter_folder",
                "translator_chapter_id": tcid,
                "chapter_number_raw": raw_num,
                "old_folder": str(old_folder),
            })
            # Требует явного решения пользователя (override create/link или удаление главы)
            if override is None and not any(u.get("translator_chapter_id") == tcid for u in unresolved):
                add_unresolved(entry, "missing_chapter_folder", str(old_folder))
        chapter_entries.append(entry)
        chapter_entry_by_tcid[tcid] = entry
        if tracker_chapter_id is not None and action == "link":
            chapter_entry_by_track_id[tracker_chapter_id] = entry
        chapter_move_depth[tcid] = len(Path(old_folder).parts)

    # --- сканирование файлов translator-глав, страницы, конфликты ----------
    moves: list[dict[str, Any]] = []
    page_updates: list[dict[str, Any]] = []
    missing_files: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    title_summaries: dict[int, dict[str, Any]] = {
        tid: {"bytes": 0, "files": 0, "chapters": 0, "pages": 0, "missing_files": 0}
        for tid in titles_by_id
    }
    page_seen_paths: dict[str, list[tuple[int, int, str]]] = {}

    for entry in chapter_entries:
        if entry.get("translator_chapter_id") is None:
            continue
        tcid = entry["translator_chapter_id"]
        tid = entry["translator_title_id"]
        ch = chapters_by_id[tcid]
        old_folder = Path(entry["old_folder"])
        new_translation_dir = Path(entry["new_translation_dir"])
        already = bool(entry["already_migrated"])
        nested = nested_norm_by_chapter.get(tcid, set())
        old_files, old_dirs = scan_chapter_owned_files(old_folder, nested)
        old_rel_set = {f["rel"] for f in old_files}
        target_files = scan_chapter_owned_files(new_translation_dir, set())[0] if already is False else old_files
        target_rel_set = {f["rel"] for f in target_files} if already is False else {f["rel"] for f in old_files}

        if already:
            entry["bytes"] = sum(f["size"] for f in old_files)
            entry["file_count"] = len(old_files)
            title_summaries[tid]["bytes"] += entry["bytes"]
            title_summaries[tid]["files"] += entry["file_count"]
        else:
            # Конфликты в целевой папке (повторный/частичный запуск)
            for f in target_files:
                if f["rel"] in old_rel_set:
                    conflicts.append({
                        "type": "target_file_exists",
                        "source": str(old_folder / f["rel"]),
                        "dest": str(new_translation_dir / f["rel"]),
                    })
            chapter_bytes = 0
            chapter_file_count = 0
            for f in old_files:
                src = str(old_folder / f["rel"])
                dst = str(new_translation_dir / f["rel"])
                digest = sha256_file(src) if hash_enabled else None
                move = {
                    "kind": "translation",
                    "chapter_uid": entry["chapter_uid"],
                    "translator_chapter_id": tcid,
                    "tracker_chapter_id": entry["tracker_chapter_id"],
                    "source": src,
                    "dest": dst,
                    "size": f["size"],
                    "mtime_ns": f["mtime_ns"],
                    "sha256": digest,
                    "depth": chapter_move_depth.get(tcid, 0),
                    "status": "planned",
                }
                if p_exists(dst):
                    # уже проверено выше как target_file_exists
                    pass
                moves.append(move)
                chapter_bytes += f["size"]
                chapter_file_count += 1
            # Файлы, уже перенесённые при прерванном запуске (исходника нет, цель есть)
            for f in target_files:
                if f["rel"] not in old_rel_set:
                    moves.append({
                        "kind": "translation",
                        "chapter_uid": entry["chapter_uid"],
                        "translator_chapter_id": tcid,
                        "tracker_chapter_id": entry["tracker_chapter_id"],
                        "source": str(old_folder / f["rel"]),
                        "dest": str(new_translation_dir / f["rel"]),
                        "size": f["size"],
                        "mtime_ns": f["mtime_ns"],
                        "sha256": None,
                        "depth": chapter_move_depth.get(tcid, 0),
                        "status": "already_moved_resume",
                    })
                    chapter_bytes += f["size"]
                    chapter_file_count += 1
            entry["bytes"] = chapter_bytes
            entry["file_count"] = chapter_file_count
            title_summaries[tid]["bytes"] += chapter_bytes
            title_summaries[tid]["files"] += chapter_file_count
        title_summaries[tid]["chapters"] += 1
        pages = pages_by_chapter.get(tcid, [])
        title_summaries[tid]["pages"] += len(pages)

        # Страницы: новые пути, отсутствующие файлы, дубли
        chapter_prefix = str(old_folder)
        for page in pages:
            old_file = page.get("file_path")
            old_clean = page.get("clean_path")
            upd = {
                "page_id": page["id"],
                "chapter_id": tcid,
                "chapter_uid": entry["chapter_uid"],
                "file_path_old": old_file,
                "file_path_new": None,
                "clean_path_old": old_clean,
                "clean_path_new": None,
                "status": page.get("status"),
            }
            for field, old_val in (("file_path", old_file), ("clean_path", old_clean)):
                if old_val is None:
                    continue
                if not is_within(old_val, old_folder) or norm_key(old_val) == norm_key(old_folder):
                    conflicts.append({
                        "type": "path_outside_chapter_folder",
                        "page_id": page["id"], "field": field,
                        "old_path": old_val, "chapter_folder": str(old_folder),
                    })
                    continue
                rel = path_rel(old_val, old_folder)
                new_val = os.path.abspath(os.path.join(str(new_translation_dir), rel))
                if not is_within(new_val, library_root):
                    conflicts.append({
                        "type": "new_path_outside_library",
                        "page_id": page["id"], "field": field,
                        "new_path": new_val, "library_root": str(library_root),
                    })
                upd[f"{field}_new"] = new_val
                # дубли путей в БД
                nk = norm_key(old_val)
                page_seen_paths.setdefault(nk, []).append((page["id"], tcid, field))
                # отсутствующие файлы
                exists_old = p_exists(old_val)
                exists_new = p_exists(new_val)
                if not exists_old and not exists_new:
                    miss = {
                        "kind": field,
                        "chapter_id": tcid,
                        "translator_chapter_id": tcid,
                        "page_id": page["id"],
                        "old_path": old_val,
                        "new_path": new_val,
                        "reason": "missing_chapter_folder" if not p_isdir(old_folder) else "file_not_found",
                    }
                    missing_files.append(miss)
                    entry["missing_files"].append(miss)
                    title_summaries[tid]["missing_files"] += 1
            page_updates.append(upd)

    for nk, occurrences in page_seen_paths.items():
        if len(occurrences) > 1:
            duplicates.append({
                "type": "duplicate_page_path",
                "normalized_path": nk,
                "occurrences": [
                    {"page_id": p, "chapter_id": c, "field": f} for p, c, f in occurrences
                ],
            })

    # --- Raw-папки трекера ------------------------------------------------
    raw_entries: list[dict[str, Any]] = []
    raw_override = overrides.get("raw", {}) or {}
    if p_isdir(raw_root):
        for series_dir in sorted(os.scandir(long_path(raw_root)), key=lambda e: e.name):
            if not series_dir.is_dir(follow_symlinks=False):
                continue
            series_path = short_path(series_dir.path)
            for chap_dir in sorted(os.scandir(series_dir.path), key=lambda e: e.name):
                if not chap_dir.is_dir(follow_symlinks=False):
                    continue
                chap_path = short_path(chap_dir.path)
                rel_key = f"{series_dir.name}/{chap_dir.name}"
                files = scan_tree(chap_path)
                manifest = None
                manifest_file = None
                images: list[dict[str, Any]] = []
                others: list[dict[str, Any]] = []
                for f in files:
                    if f["rel"].lower() == "manifest.json" and os.path.dirname(f["rel"]) == "":
                        manifest_file = f
                        try:
                            manifest = read_json(f["abs"])
                        except Exception as exc:
                            conflicts.append({
                                "type": "invalid_raw_manifest",
                                "path": f["abs"], "error": str(exc),
                            })
                        continue
                    ext = os.path.splitext(f["rel"])[1].lower()
                    if ext in IMAGE_EXTS:
                        images.append(f)
                    else:
                        others.append(f)
                mapped_id: int | None = None
                map_source = None
                if manifest and isinstance(manifest, dict):
                    ch_info = manifest.get("chapter") or {}
                    if isinstance(ch_info, dict) and ch_info.get("id") is not None:
                        try:
                            mapped_id = int(ch_info["id"])
                            map_source = "manifest"
                        except (TypeError, ValueError):
                            mapped_id = None
                if rel_key in raw_override and raw_override[rel_key] is not None:
                    try:
                        mapped_id = parse_raw_override(raw_override[rel_key])
                        map_source = "override"
                    except MigrationError as exc:
                        conflicts.append({"type": "bad_raw_override", "key": rel_key, "error": str(exc)})
                raw_entries.append({
                    "key": rel_key,
                    "source_dir": chap_path,
                    "series_dir_name": series_dir.name,
                    "chapter_dir_name": chap_dir.name,
                    "tracker_chapter_id": mapped_id,
                    "map_source": map_source,
                    "manifest": manifest,
                    "manifest_file": manifest_file,
                    "images": images,
                    "other_files": others,
                    "bytes": sum(f["size"] for f in images),
                })

    # Сопоставление raw-папок с главами трекера
    raw_by_tracker_id: dict[int, dict[str, Any]] = {}
    raw_unknown: list[dict[str, Any]] = []
    for re_entry in raw_entries:
        if re_entry["other_files"]:
            conflicts.append({
                "type": "raw_unexpected_files",
                "source_dir": re_entry["source_dir"],
                "files": [f["rel"] for f in re_entry["other_files"]],
            })
        tcid = re_entry["tracker_chapter_id"]
        if tcid is None:
            unresolved.append({
                "translator_chapter_id": None,
                "translator_title_id": None,
                "tracker_series_id": None,
                "chapter_number_raw": None,
                "reason": "raw_mapping_required",
                "detail": re_entry["key"],
            })
            raw_unknown.append({
                "key": re_entry["key"], "source_dir": re_entry["source_dir"],
                "reason": "no_manifest_or_override",
            })
            continue
        tchap = tracker_chapters_by_id.get(tcid)
        if tchap is None:
            conflicts.append({
                "type": "raw_chapter_not_in_tracker",
                "source_dir": re_entry["source_dir"], "tracker_chapter_id": tcid,
                "key": re_entry["key"],
            })
            raw_unknown.append({
                "key": re_entry["key"], "source_dir": re_entry["source_dir"],
                "reason": "tracker_chapter_missing", "tracker_chapter_id": tcid,
            })
            continue
        if tcid in raw_by_tracker_id:
            conflicts.append({
                "type": "duplicate_raw_mapping",
                "tracker_chapter_id": tcid,
                "keys": [raw_by_tracker_id[tcid]["key"], re_entry["key"]],
            })
            continue
        # Проверка манифеста
        manifest = re_entry.get("manifest")
        if isinstance(manifest, dict):
            m_ch = manifest.get("chapter") or {}
            m_series = manifest.get("series") or {}
            if isinstance(m_ch, dict) and m_ch.get("id") is not None and int(m_ch["id"]) != tcid:
                conflicts.append({
                    "type": "raw_manifest_chapter_mismatch",
                    "key": re_entry["key"], "manifest_chapter_id": m_ch.get("id"),
                    "mapped_tracker_chapter_id": tcid,
                })
            if isinstance(m_series, dict) and m_series.get("id") is not None and int(m_series["id"]) != tchap["series_id"]:
                warnings.append({
                    "type": "raw_manifest_series_mismatch",
                    "key": re_entry["key"], "manifest_series_id": m_series.get("id"),
                    "tracker_series_id": tchap["series_id"],
                })
            page_count = manifest.get("page_count")
            if page_count is not None and int(page_count) != len(re_entry["images"]):
                warnings.append({
                    "type": "raw_manifest_page_count_mismatch",
                    "key": re_entry["key"], "manifest_page_count": page_count,
                    "actual_images": len(re_entry["images"]),
                })
        if tchap.get("raw_pages") is not None and int(tchap["raw_pages"]) != len(re_entry["images"]):
            warnings.append({
                "type": "raw_pages_count_mismatch",
                "tracker_chapter_id": tcid, "db_raw_pages": tchap["raw_pages"],
                "actual_images": len(re_entry["images"]),
            })
        raw_by_tracker_id[tcid] = re_entry

    # Главы трекера с raw-полями, для которых папка не найдена
    raw_not_found: list[dict[str, Any]] = []
    raw_already_migrated: list[dict[str, Any]] = []
    for c in tk["chapters"]:
        tcid = c["id"]
        raw_path = c.get("raw_path")
        has_raw = bool(raw_path) or c.get("raw_status") not in (None, "none")
        if not has_raw:
            continue
        if raw_path and is_within(raw_path, library_root) and p_isdir(raw_path):
            raw_already_migrated.append({
                "tracker_chapter_id": tcid, "raw_path": raw_path,
                "raw_pages": c.get("raw_pages"),
                "image_count": len([f for f in scan_tree(raw_path) if os.path.splitext(f["rel"])[1].lower() in IMAGE_EXTS]),
            })
            continue
        if tcid in raw_by_tracker_id:
            continue
        raw_not_found.append({
            "tracker_chapter_id": tcid,
            "series_id": c["series_id"],
            "number": c.get("number"),
            "label": c.get("label"),
            "raw_status": c.get("raw_status"),
            "raw_path": raw_path,
            "reason": "folder_not_found",
        })

    # --- Главы трекера без проекта переводчика, но с raw-артефактами ------
    # (например, главы 224/226/227) — создаём для них папку главы и sidecar.
    tracker_only_raw_ids = sorted(
        tcid for tcid in raw_by_tracker_id
        if tcid not in chapter_entry_by_track_id and tcid in tracker_chapters_by_id
    )
    for tcid in tracker_only_raw_ids:
        tc = tracker_chapters_by_id[tcid]
        sid = tc["series_id"]
        if sid not in tracker_series_uid:
            conflicts.append({"type": "tracker_only_raw_series_unknown", "tracker_chapter_id": tcid, "series_id": sid})
            continue
        tid_for_series = mapped_tid_by_sid.get(sid)
        if tid_for_series is None:
            conflicts.append({
                "type": "tracker_only_raw_has_no_library_series",
                "tracker_chapter_id": tcid, "series_id": sid,
            })
            continue
        title_entry = title_entry_by_tid[tid_for_series]
        existing_uid = (tc.get("uid") or "").strip() if tk["has_uid_chapters"] else ""
        c_uid = existing_uid or make_uid("tracker-chapter", tcid)
        num = None
        if tc.get("number") is not None:
            try:
                num = Decimal(str(tc["number"]))
            except InvalidOperation:
                num = None
        c_slug = chapter_slug(num)
        if title_entry["already_migrated"]:
            series_folder = Path(title_entry["new_folder"])
        else:
            series_folder = Path(title_entry["new_folder"])
        new_chapter_dir = series_folder / "chapters" / f"c_{uid12(c_uid)}_{c_slug}"
        new_translation_dir = None
        entry = {
            "chapter_uid": c_uid,
            "series_uid": tracker_series_uid[sid],
            "translator_title_id": tid_for_series,
            "tracker_series_id": sid,
            "translator_chapter_id": None,
            "tracker_chapter_id": tcid,
            "tracker_chapter_action": "existing_only",
            "number": decimal_to_str(num),
            "kind": tc.get("kind") or "regular",
            "label": tc.get("label"),
            "chapter_number_raw": None,
            "chapter_number_parsed": decimal_to_str(num),
            "parse_reason": None,
            "parse_note": None,
            "slug": c_slug,
            "old_folder": None,
            "new_chapter_dir": str(new_chapter_dir),
            "new_translation_dir": None,
            "already_migrated": False,
            "missing_translator_folder": False,
            "has_translation": False,
            "page_count": 0,
            "bytes": 0,
            "file_count": 0,
            "missing_files": [],
            "warnings": [],
        }
        chapter_entries.append(entry)
        chapter_entry_by_track_id[tcid] = entry

    # Уже мигрированные tracker-only raw-главы (повторный запуск): добавляем в план,
    # чтобы их chapter.json учитывался в sidecar и инвентаре.
    for ra in raw_already_migrated:
        tcid = int(ra["tracker_chapter_id"])
        if tcid in chapter_entry_by_track_id:
            continue
        tc = tracker_chapters_by_id.get(tcid)
        if tc is None:
            continue
        sid = tc["series_id"]
        tid_for_series = mapped_tid_by_sid.get(sid)
        if tid_for_series is None or sid not in tracker_series_uid:
            continue
        existing_uid = (tc.get("uid") or "").strip() if tk["has_uid_chapters"] else ""
        c_uid = existing_uid or make_uid("tracker-chapter", tcid)
        num = None
        if tc.get("number") is not None:
            try:
                num = Decimal(str(tc["number"]))
            except InvalidOperation:
                num = None
        raw_path = Path(ra["raw_path"])
        new_chapter_dir = raw_path.parent
        c_slug = chapter_slug(num)
        entry = {
            "chapter_uid": c_uid,
            "series_uid": tracker_series_uid[sid],
            "translator_title_id": tid_for_series,
            "tracker_series_id": sid,
            "translator_chapter_id": None,
            "tracker_chapter_id": tcid,
            "tracker_chapter_action": "existing_only",
            "number": decimal_to_str(num),
            "kind": tc.get("kind") or "regular",
            "label": tc.get("label"),
            "chapter_number_raw": None,
            "chapter_number_parsed": decimal_to_str(num),
            "parse_reason": None,
            "parse_note": None,
            "slug": c_slug,
            "old_folder": None,
            "new_chapter_dir": str(new_chapter_dir),
            "new_translation_dir": None,
            "already_migrated": True,
            "missing_translator_folder": False,
            "has_translation": False,
            "page_count": 0,
            "bytes": sum(f["size"] for f in scan_tree(raw_path)),
            "file_count": len(scan_tree(raw_path)),
            "missing_files": [],
            "warnings": [],
        }
        chapter_entries.append(entry)
        chapter_entry_by_track_id[tcid] = entry

    # --- raw-перемещения --------------------------------------------------
    tracker_raw_updates: list[dict[str, Any]] = []
    for tcid in sorted(raw_by_tracker_id):
        re_entry = raw_by_tracker_id[tcid]
        tchap = tracker_chapters_by_id.get(tcid)
        if tchap is None:
            continue
        chapter_entry = chapter_entry_by_track_id.get(tcid)
        if chapter_entry is None:
            conflicts.append({
                "type": "raw_without_chapter_entry",
                "tracker_chapter_id": tcid, "key": re_entry["key"],
            })
            continue
        new_chapter_dir = Path(chapter_entry["new_chapter_dir"])
        target_raw_dir = new_chapter_dir / "raw"
        existing_target_files = scan_tree(target_raw_dir)
        target_rel = {f["rel"]: f for f in existing_target_files}
        source_images = re_entry["images"]
        source_rel = {f["rel"] for f in source_images}
        for f in existing_target_files:
            if f["rel"] in source_rel:
                conflicts.append({
                    "type": "target_raw_file_exists",
                    "source": os.path.join(re_entry["source_dir"], f["rel"]),
                    "dest": str(target_raw_dir / f["rel"]),
                })
        for f in source_images:
            src = os.path.join(re_entry["source_dir"], f["rel"])
            dst = str(target_raw_dir / f["rel"])
            digest = sha256_file(src) if hash_enabled else None
            if not p_exists(dst):
                moves.append({
                    "kind": "raw",
                    "chapter_uid": chapter_entry["chapter_uid"],
                    "translator_chapter_id": chapter_entry["translator_chapter_id"],
                    "tracker_chapter_id": tcid,
                    "source": src,
                    "dest": dst,
                    "size": f["size"],
                    "mtime_ns": f["mtime_ns"],
                    "sha256": digest,
                    "depth": len(Path(re_entry["source_dir"]).parts),
                    "status": "planned",
                })
            chapter_entry["bytes"] += f["size"]
            chapter_entry["file_count"] += 1
        # Уже перенесённые файлы (resume)
        for f in existing_target_files:
            if f["rel"] not in source_rel:
                moves.append({
                    "kind": "raw",
                    "chapter_uid": chapter_entry["chapter_uid"],
                    "translator_chapter_id": chapter_entry["translator_chapter_id"],
                    "tracker_chapter_id": tcid,
                    "source": os.path.join(re_entry["source_dir"], f["rel"]),
                    "dest": str(target_raw_dir / f["rel"]),
                    "size": f["size"],
                    "mtime_ns": f["mtime_ns"],
                    "sha256": None,
                    "depth": len(Path(re_entry["source_dir"]).parts),
                    "status": "already_moved_resume",
                })
                chapter_entry["bytes"] += f["size"]
                chapter_entry["file_count"] += 1
        if re_entry.get("manifest_file"):
            mf = re_entry["manifest_file"]
            moves.append({
                "kind": "raw_manifest",
                "chapter_uid": chapter_entry["chapter_uid"],
                "translator_chapter_id": chapter_entry["translator_chapter_id"],
                "tracker_chapter_id": tcid,
                "source": mf["abs"],
                "dest": str(backup_dir / "raw_manifests" / str(tcid) / "manifest.json"),
                "size": mf["size"],
                "mtime_ns": mf["mtime_ns"],
                "sha256": sha256_file(mf["abs"]) if hash_enabled else None,
                "depth": len(Path(re_entry["source_dir"]).parts),
                "status": "planned",
            })
        raw_update = {
            "tracker_chapter_id": tcid,
            "series_id": tchap["series_id"],
            "old_raw_path": tchap.get("raw_path"),
            "new_raw_path": str(target_raw_dir),
            "raw_pages": len(source_images),
            "raw_status": "ready",
            "source_dir": re_entry["source_dir"],
            "source_key": re_entry["key"],
            "map_source": re_entry.get("map_source"),
            "remapped_from_legacy_path": bool(tchap.get("raw_path") and not p_isdir(tchap["raw_path"])),
            "manifest_moved_to": str(backup_dir / "raw_manifests" / str(tcid) / "manifest.json") if re_entry.get("manifest_file") else None,
        }
        tracker_raw_updates.append(raw_update)
        title_summaries[chapter_entry["translator_title_id"]]["bytes"] += sum(f["size"] for f in source_images)
        title_summaries[chapter_entry["translator_title_id"]]["files"] += len(source_images)

    # --- связи трекера ----------------------------------------------------
    title_links = []
    for te in title_entries:
        title_links.append({
            "series_uid": te["series_uid"],
            "tracker_series_id": te["tracker_series_id"],
            "translator_title_id": te["translator_title_id"],
        })
    created_series = []
    for te in title_entries:
        if te["tracker_series_action"] == "create_new":
            created_series.append({
                "translator_title_id": te["translator_title_id"],
                "series_uid": te["series_uid"],
                "title_original": te["name"],
                "title_ru": te["name"],
                "platform": "other",
                "source_url": f"library://{te['series_uid']}",
                "is_tracked": 0,
                "status": "ongoing",
            })
    series_uids = []
    for s in sorted(tk["series"], key=lambda x: x["id"]):
        sid = s["id"]
        series_uids.append({
            "series_id": sid,
            "uid": tracker_series_uid[sid],
            "linked_translator_title_id": mapped_tid_by_sid.get(sid),
            "existing_uid": tracker_series_uid_sources.get(sid),
        })
    existing_tracker_uid_by_id: dict[int, str] = {}
    for c in sorted(tk["chapters"], key=lambda x: x["id"]):
        tcid = c["id"]
        linked_entry = chapter_entry_by_track_id.get(tcid)
        existing = (c.get("uid") or "").strip() if tk["has_uid_chapters"] else ""
        if linked_entry is not None and linked_entry.get("translator_chapter_id") is not None:
            uid = linked_entry["chapter_uid"]
            linked_tcid = linked_entry["translator_chapter_id"]
        else:
            uid = existing or make_uid("tracker-chapter", tcid)
            linked_tcid = None
        if existing and existing != uid:
            conflicts.append({
                "type": "tracker_chapter_uid_conflict",
                "tracker_chapter_id": tcid, "existing_uid": existing, "expected_uid": uid,
            })
        existing_tracker_uid_by_id[tcid] = uid
    chapter_uids = [
        {
            "chapter_id": c["id"],
            "uid": existing_tracker_uid_by_id[c["id"]],
            "existing_uid": ((c.get("uid") or "").strip() if tk["has_uid_chapters"] else "") or None,
            "linked_translator_chapter_id": (
                chapter_entry_by_track_id[c["id"]]["translator_chapter_id"]
                if c["id"] in chapter_entry_by_track_id
                and chapter_entry_by_track_id[c["id"]].get("translator_chapter_id") is not None
                else None
            ),
        }
        for c in sorted(tk["chapters"], key=lambda x: x["id"])
    ]
    created_chapters = []
    chapter_links = []
    for ce in chapter_entries:
        if ce.get("translator_chapter_id") is None:
            continue
        act = ce["tracker_chapter_action"]
        if act == "create":
            created_chapters.append({
                "translator_chapter_id": ce["translator_chapter_id"],
                "chapter_uid": ce["chapter_uid"],
                "translator_title_id": ce["translator_title_id"],
                "tracker_series_id": ce["tracker_series_id"],
                "number": ce["number"],
                "kind": ce["kind"],
                "label": ce["label"],
            })
        if act in ("link", "create"):
            chapter_links.append({
                "chapter_uid": ce["chapter_uid"],
                "series_uid": ce["series_uid"],
                "translator_chapter_id": ce["translator_chapter_id"],
                "tracker_chapter_id": ce["tracker_chapter_id"],
                "tracker_series_id": ce["tracker_series_id"],
                "translator_title_id": ce["translator_title_id"],
            })

    # --- неучтённые/лишние элементы в старых папках ----------------------
    unowned: list[dict[str, Any]] = []
    title_folder_norms = {
        norm_key(t["folder_path"]): t for t in tr["titles"]
    }
    chapter_folder_norms_by_title: dict[int, list[str]] = {}
    for ch in tr["chapters"]:
        chapter_folder_norms_by_title.setdefault(ch["title_id"], []).append(
            norm_key(all_chapter_folders[ch["id"]])
        )
    for t in sorted(tr["titles"], key=lambda x: x["id"]):
        tf = Path(os.path.abspath(t["folder_path"]))
        if not p_isdir(tf):
            warnings.append({"type": "missing_title_folder", "translator_title_id": t["id"], "folder": str(tf)})
            continue
        chap_norms = chapter_folder_norms_by_title.get(t["id"], [])
        try:
            entries = sorted(os.scandir(long_path(tf)), key=lambda e: e.name)
        except OSError:
            continue
        for entry in entries:
            full = short_path(entry.path)
            nk = norm_key(full)
            owned = any(cn == nk or is_within(cn, nk) for cn in chap_norms)
            if owned:
                continue
            summary = summarize_path(full)
            unowned.append({
                "scope": "title_folder",
                "translator_title_id": t["id"],
                "translator_title_name": t["name"],
                "path": full,
                "name": entry.name,
                **summary,
            })

    # Общий базовый каталог и элементы вне папок тайтлов (но внутри базы).
    # При повторном запуске пути уже внутри библиотеки — старого базового каталога нет.
    legacy_title_folders = [
        os.path.abspath(t["folder_path"]) for t in tr["titles"]
        if not is_within(t["folder_path"], library_root)
    ]
    if legacy_title_folders:
        try:
            source_base = Path(os.path.commonpath(legacy_title_folders))
        except ValueError:
            source_base = None
    else:
        source_base = None
    if source_base is not None and p_isdir(source_base):
        title_norms = [norm_key(t["folder_path"]) for t in tr["titles"]]

        def collect_base_extras(cur_path: str, rel_prefix: str = "") -> None:
            try:
                entries = sorted(os.scandir(long_path(cur_path)), key=lambda e: e.name)
            except OSError:
                return
            for entry in entries:
                full = short_path(entry.path)
                nk = norm_key(full)
                if nk in title_norms:
                    continue
                if any(is_within(tn, nk) for tn in title_norms):
                    if entry.is_dir(follow_symlinks=False):
                        collect_base_extras(full, os.path.join(rel_prefix, entry.name))
                    continue
                summary = summarize_path(full)
                unowned.append({
                    "scope": "legacy_base",
                    "translator_title_id": None,
                    "translator_title_name": None,
                    "path": full,
                    "name": os.path.join(rel_prefix, entry.name) if rel_prefix else entry.name,
                    **summary,
                })

        collect_base_extras(str(source_base))

    # --- sidecar-файлы и проверка целевых путей --------------------------
    sidecar_series_entries = []
    sidecar_chapter_entries = []
    planned_library_dests = {norm_key(m["dest"]) for m in moves if m["kind"] in ("translation", "raw")}
    planned_sidecar_paths = set()
    for te in title_entries:
        sc = os.path.join(te["new_folder"], "series.json")
        planned_sidecar_paths.add(norm_key(sc))
        if p_exists(sc):
            try:
                existing_sc = read_json(sc)
                uid = existing_sc.get("uid") if isinstance(existing_sc, dict) else None
            except Exception as exc:
                uid = None
                conflicts.append({"type": "malformed_sidecar", "path": sc, "error": str(exc)})
            if uid == te["series_uid"]:
                status = "existing_ok"
            else:
                status = "conflict"
                if not any(c.get("path") == sc for c in conflicts):
                    conflicts.append({
                        "type": "sidecar_conflict", "path": sc,
                        "existing_uid": uid, "expected_uid": te["series_uid"],
                    })
        else:
            status = "new"
        sidecar_series_entries.append({"path": sc, "uid": te["series_uid"], "status": status})
    for ce in chapter_entries:
        sc = os.path.join(ce["new_chapter_dir"], "chapter.json")
        planned_sidecar_paths.add(norm_key(sc))
        if p_exists(sc):
            try:
                existing_sc = read_json(sc)
                uid = existing_sc.get("uid") if isinstance(existing_sc, dict) else None
            except Exception as exc:
                uid = None
                conflicts.append({"type": "malformed_sidecar", "path": sc, "error": str(exc)})
            if uid == ce["chapter_uid"]:
                status = "existing_ok"
            else:
                status = "conflict"
                if not any(c.get("path") == sc for c in conflicts):
                    conflicts.append({
                        "type": "sidecar_conflict", "path": sc,
                        "existing_uid": uid, "expected_uid": ce["chapter_uid"],
                    })
        else:
            status = "new"
        sidecar_chapter_entries.append({"path": sc, "uid": ce["chapter_uid"], "status": status})

    # Неожиданные существующие файлы в целевых папках серий/глав
    # (файлы уже мигрированных глав при повторном запуске считаются ожидаемыми)
    for ce in chapter_entries:
        if ce.get("already_migrated") and ce.get("new_chapter_dir") and p_isdir(ce["new_chapter_dir"]):
            for f in scan_tree(ce["new_chapter_dir"]):
                planned_library_dests.add(norm_key(f["abs"]))
    target_series_dirs = sorted({te["new_folder"] for te in title_entries})
    for sd in target_series_dirs:
        if not p_isdir(sd):
            continue
        sd_norm = norm_key(sd)
        for f in scan_tree(sd):
            fk = norm_key(f["abs"])
            if fk in planned_library_dests or fk in planned_sidecar_paths:
                continue
            conflicts.append({
                "type": "unexpected_existing_target_file",
                "path": f["abs"],
            })

    # Проверка, что все целевые пути внутри библиотеки
    # (raw_manifest переносится в папку бэкапа на SSD — это служебный файл, не артефакт библиотеки)
    for m in moves:
        if m["kind"] == "raw_manifest":
            continue
        if not is_within(m["dest"], library_root):
            conflicts.append({
                "type": "move_dest_outside_library",
                "source": m["source"], "dest": m["dest"], "library_root": str(library_root),
            })
    for te in title_entries:
        if not is_within(te["new_folder"], library_root):
            conflicts.append({"type": "series_dest_outside_library", "path": te["new_folder"]})
    for ce in chapter_entries:
        if not is_within(ce["new_chapter_dir"], library_root):
            conflicts.append({"type": "chapter_dest_outside_library", "path": ce["new_chapter_dir"]})

    # --- Сводка аудита ----------------------------------------------------
    clean_chapters = 0
    translated_chapters = 0
    clean_files = 0
    translated_files = 0
    for ch in tr["chapters"]:
        folder = Path(all_chapter_folders[ch["id"]])
        nested = nested_norm_by_chapter.get(ch["id"], set())
        files, _ = scan_chapter_owned_files(folder, nested)
        has_clean = any(f["rel"].split(os.sep)[0].lower() == "clean" for f in files)
        has_trans = any(f["rel"].split(os.sep)[0].lower() == "translated" for f in files)
        if has_clean:
            clean_chapters += 1
            clean_files += sum(1 for f in files if f["rel"].split(os.sep)[0].lower() == "clean")
        if has_trans:
            translated_chapters += 1
            translated_files += sum(1 for f in files if f["rel"].split(os.sep)[0].lower() == "translated")

    titles_audit = []
    for t in sorted(tr["titles"], key=lambda x: x["id"]):
        tid = t["id"]
        ts = title_summaries[tid]
        titles_audit.append({
            "translator_title_id": tid,
            "name": t["name"],
            "folder_path": t["folder_path"],
            "exists": p_isdir(t["folder_path"]),
            "chapters": ts["chapters"],
            "pages": ts["pages"],
            "files": ts["files"],
            "bytes": ts["bytes"],
            "missing_files": ts["missing_files"],
            "series_uid": title_uid_by_tid[tid],
            "new_folder": title_entry_by_tid[tid]["new_folder"] if tid in title_entry_by_tid else None,
        })

    chapters_audit = []
    for ch in sorted(tr["chapters"], key=lambda x: (x["title_id"], x["id"])):
        tcid = ch["id"]
        ce = chapter_entry_by_tcid.get(tcid)
        chapters_audit.append({
            "translator_chapter_id": tcid,
            "translator_title_id": ch["title_id"],
            "chapter_number": ch["chapter_number"],
            "folder_path": ch["folder_path"],
            "exists": p_isdir(ch["folder_path"]),
            "pages": len(pages_by_chapter.get(tcid, [])),
            "files": ce["file_count"] if ce else 0,
            "bytes": ce["bytes"] if ce else 0,
            "missing_files": len(ce["missing_files"]) if ce else 0,
            "chapter_uid": chapter_uid_by_tcid[tcid],
            "tracker_chapter_action": ce["tracker_chapter_action"] if ce else None,
            "tracker_chapter_id": ce["tracker_chapter_id"] if ce else None,
        })

    audit = {
        "generated_at": timestamp,
        "library_root": str(library_root),
        "source_base": str(source_base) if source_base else None,
        "tracker_db": str(tracker_db),
        "translator_db": str(translator_db),
        "data_dir": str(data_dir),
        "translator": {
            "counts": tr["counts"],
            "statuses": tr["statuses"],
            "titles": titles_audit,
            "chapters": chapters_audit,
            "clean_chapters": clean_chapters,
            "clean_files": clean_files,
            "translated_chapters": translated_chapters,
            "translated_files": translated_files,
        },
        "tracker": {
            "counts": tk["counts"],
            "extra_counts": tk["extra_counts"],
            "series_count": len(tk["series"]),
            "chapters_count": len(tk["chapters"]),
            "series": [
                {
                    "id": s["id"], "title_original": s["title_original"],
                    "title_ru": s.get("title_ru"), "platform": s["platform"],
                    "source_url": s["source_url"], "is_tracked": s.get("is_tracked"),
                    "uid": tracker_series_uid.get(s["id"]),
                }
                for s in sorted(tk["series"], key=lambda x: x["id"])
            ],
        },
        "legacy_raw": {
            "raw_root": str(raw_root),
            "entries": [
                {
                    "key": e["key"], "source_dir": e["source_dir"],
                    "tracker_chapter_id": e["tracker_chapter_id"],
                    "map_source": e["map_source"],
                    "images": len(e["images"]), "bytes": e["bytes"],
                    "other_files": [f["rel"] for f in e["other_files"]],
                    "has_manifest": bool(e.get("manifest_file")),
                }
                for e in raw_entries
            ],
            "not_found": raw_not_found,
            "already_migrated": raw_already_migrated,
            "unknown": raw_unknown,
        },
        "missing_files": missing_files,
        "missing_files_by_chapter": _group_missing(missing_files),
        "duplicates": duplicates,
        "unowned": unowned,
        "warnings": warnings,
        "conflicts": conflicts,
        "unresolved_overrides": unresolved,
    }

    plan = {
        "schema_version": 1,
        "generated_at": timestamp,
        "mode": "apply" if args.apply else "dry-run",
        "library_root": str(library_root),
        "source_base": str(source_base) if source_base else None,
        "tracker_db": str(tracker_db),
        "translator_db": str(translator_db),
        "backup_dir": str(backup_dir),
        "same_volume": (drive_of(library_root) == drive_of(source_base)) if source_base else None,
        "hash_enabled": hash_enabled,
        "skip_tracker": skip_tracker,
        "overrides_file": str(Path(args.map_overrides).resolve()) if args.map_overrides else None,
        "counts_before": {
            "translator": tr["counts"],
            "translator_statuses": tr["statuses"],
            "tracker": tk["counts"],
            "tracker_extra": tk["extra_counts"],
        },
        "audit_summary": {
            "translation_files": sum(1 for m in moves if m["kind"] == "translation"),
            "translation_bytes": sum(m["size"] for m in moves if m["kind"] == "translation"),
            "raw_files": sum(1 for m in moves if m["kind"] == "raw"),
            "raw_bytes": sum(m["size"] for m in moves if m["kind"] == "raw"),
            "raw_manifest_files": sum(1 for m in moves if m["kind"] == "raw_manifest"),
            "missing_files": len(missing_files),
            "unowned_items": len(unowned),
            "clean_chapters": clean_chapters,
            "clean_files": clean_files,
            "translated_chapters": translated_chapters,
            "translated_files": translated_files,
        },
        "titles": title_entries,
        "chapters": chapter_entries,
        "moves": moves,
        "page_updates": page_updates,
        "tracker_updates": {
            "series_uids": series_uids,
            "chapter_uids": chapter_uids,
            "created_series": created_series,
            "created_chapters": created_chapters,
            "series_links": title_links,
            "chapter_links": chapter_links,
            "raw_updates": tracker_raw_updates,
        },
        "sidecars": {
            "series": sidecar_series_entries,
            "chapters": sidecar_chapter_entries,
            "contents_hint": "series.json/chapter.json создаются из БД; существующие с тем же UID не перезаписываются",
        },
        "conflicts": conflicts,
        "unresolved_overrides": unresolved,
        "missing_files": missing_files,
        "raw_not_found": raw_not_found,
        "raw_unknown": raw_unknown,
        "raw_already_migrated": raw_already_migrated,
        "warnings": warnings,
        "unowned": unowned,
    }
    return json_safe(plan), json_safe(audit)


def default_data_dir() -> Path:
    return DEFAULT_DATA_DIR


def _group_missing(missing_files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[int, str], dict[str, Any]] = {}
    for m in missing_files:
        key = (m["chapter_id"], m["kind"])
        g = grouped.setdefault(key, {
            "chapter_id": m["chapter_id"],
            "kind": m["kind"],
            "reason": m["reason"],
            "count": 0,
            "files": [],
        })
        g["count"] += 1
        g["files"].append(m["old_path"])
    return list(grouped.values())


# ---------------------------------------------------------------------------
# Отчёт
# ---------------------------------------------------------------------------

def build_overrides_template(plan: dict[str, Any]) -> dict[str, Any]:
    chapters: dict[str, Any] = {}
    for u in plan.get("unresolved_overrides", []):
        tcid = u.get("translator_chapter_id")
        if tcid is None:
            continue
        key = str(tcid)
        if key not in chapters:
            chapters[key] = {
                "action": None,
                "reason": u.get("reason"),
                "translator_title_id": u.get("translator_title_id"),
                "tracker_series_id": u.get("tracker_series_id"),
                "chapter_number": u.get("chapter_number_raw"),
            }
    raw: dict[str, Any] = {}
    for u in plan.get("unresolved_overrides", []):
        if u.get("reason") == "raw_mapping_required":
            raw[u.get("detail") or ""] = None
    return {
        "_comment": (
            "Шаблон ручных переопределений. Для глав: "
            "{\"action\":\"link\",\"tracker_chapter_id\":N} — привязать к существующей главе трекера; "
            "{\"action\":\"create\",\"number\":12.5,\"kind\":\"regular\",\"label\":\"...\"} — создать новую. "
            "Для новых серий: {\"titles\":{\"17\":{\"action\":\"create\"}}}. "
            "Для raw: {\"raw\":{\"папка/глава\":{\"tracker_chapter_id\":N}}}."
        ),
        "titles": {},
        "chapters": chapters,
        "raw": raw,
    }


def render_report(plan: dict[str, Any], audit: dict[str, Any], verification: dict[str, Any] | None = None) -> str:
    lines: list[str] = []
    mode = "APPLY" if plan.get("mode") == "apply" else "DRY-RUN"
    lines.append("=" * 78)
    lines.append(f"МИГРАЦИЯ БИБЛИОТЕКИ MANGA — {mode}")
    lines.append("=" * 78)
    lines.append(f"Сформировано: {plan.get('generated_at')}")
    lines.append(f"Корень библиотеки: {plan.get('library_root')}")
    lines.append(f"Источник (старая база): {plan.get('source_base')}")
    lines.append(f"БД трекера: {plan.get('tracker_db')}")
    lines.append(f"БД переводчика: {plan.get('translator_db')}")
    lines.append(f"Папка отчёта/бэкапа: {plan.get('backup_dir')}")
    same = plan.get("same_volume")
    if same is True:
        lines.append("Том библиотеки совпадает с томом источника: перемещение = rename (без копирования).")
    elif same is False:
        lines.append("ВНИМАНИЕ: библиотека на другом томе — файлы будут копироваться с проверкой и удалением исходника.")
    lines.append(f"SHA-256 инвентарь: {'включён' if plan.get('hash_enabled') else 'выключен (размер + mtime)'}")
    lines.append("")

    cb = plan["counts_before"]
    tr_c = cb["translator"]
    tk_c = cb["tracker"]
    lines.append("--- Контрольные количества (аудит) ---")
    lines.append(
        f"Переводчик: тайтлов={tr_c['titles']}, глав={tr_c['chapters']}, страниц={tr_c['pages']}, "
        f"блоков={tr_c['text_blocks']}, глоссарий={tr_c['glossary']}"
    )
    lines.append("Статусы страниц: " + ", ".join(f"{k}={v}" for k, v in sorted(cb["translator_statuses"].items())))
    lines.append(f"Трекер: серий={tk_c['series']}, глав={tk_c['chapters']}, jobs={tk_c['jobs']}, check_runs={tk_c['check_runs']}")
    if cb.get("tracker_extra"):
        lines.append("Связи/этапы трекера сейчас: " + ", ".join(f"{k}={v}" for k, v in cb["tracker_extra"].items()))
    summ = plan["audit_summary"]
    lines.append(
        f"Файлы перевода: глав с clean/={summ['clean_chapters']} ({summ['clean_files']} файлов), "
        f"с translated/={summ['translated_chapters']} ({summ['translated_files']} файлов)"
    )
    lines.append(
        f"К переносу: translation-файлов={summ['translation_files']} "
        f"({_fmt_bytes(summ['translation_bytes'])}), "
        f"raw-файлов={summ['raw_files']} ({_fmt_bytes(summ['raw_bytes'])})"
    )
    lines.append("")

    lines.append("--- Соответствие тайтлов и папки серий ---")
    for te in plan["titles"]:
        tinfo = next((x for x in audit["translator"]["titles"] if x["translator_title_id"] == te["translator_title_id"]), None)
        if te["tracker_series_action"] == "create_new":
            map_txt = "НОВАЯ серия трекера"
        else:
            map_txt = f"серия трекера #{te['tracker_series_id']}"
        lines.append(
            f"  T{te['translator_title_id']:>2} -> {map_txt}: {te['name']}"
        )
        if tinfo:
            lines.append(
                f"      глав={tinfo['chapters']}, страниц={tinfo['pages']}, файлов={tinfo['files']}, "
                f"объём={_fmt_bytes(tinfo['bytes'])}"
            )
        lines.append(f"      {te['old_folder']}")
        lines.append(f"      -> {te['new_folder']}")
    lines.append("")

    acts: dict[str, int] = {}
    for ce in plan["chapters"]:
        if ce.get("translator_chapter_id") is None:
            continue
        acts[ce["tracker_chapter_action"]] = acts.get(ce["tracker_chapter_action"], 0) + 1
    lines.append("--- Сопоставление глав переводчика ---")
    lines.append(
        f"Всего глав переводчика={sum(1 for c in plan['chapters'] if c.get('translator_chapter_id') is not None)}: "
        f"привязано к существующим={acts.get('link', 0)}, "
        f"будет создано в трекере={acts.get('create', 0)}, "
        f"требуют решения={acts.get('unresolved', 0)}"
    )
    creates = [c for c in plan["chapters"] if c.get("tracker_chapter_action") == "create"]
    if creates:
        lines.append("Новые главы трекера (номер/подпись из переводчика):")
        by_tid: dict[int, list[dict[str, Any]]] = {}
        for ce in creates:
            by_tid.setdefault(ce["translator_title_id"], []).append(ce)
        for tid in sorted(by_tid):
            nums = ", ".join(str(x["number"]) for x in by_tid[tid])
            lines.append(f"  T{tid}: {nums}")
    new_series = [te for te in plan["titles"] if te["tracker_series_action"] == "create_new"]
    if new_series:
        lines.append("Новые серии трекера: " + ", ".join(f"T{te['translator_title_id']} «{te['name']}»" for te in new_series))
    tr_only = [c for c in plan["chapters"] if c.get("translator_chapter_id") is None]
    if tr_only:
        lines.append("Главы трекера без проекта переводчика, но с raw (получат папку raw и chapter.json):")
        for ce in tr_only:
            lines.append(
                f"  tracker chapter #{ce['tracker_chapter_id']} (series #{ce['tracker_series_id']}), "
                f"number={ce['number']}, label={ce['label']}"
            )
    lines.append("")

    if plan.get("unresolved_overrides"):
        lines.append("--- ТРЕБУЮТ РУЧНОГО ПОДТВЕРЖДЕНИЯ (--map-overrides) ---")
        for u in plan["unresolved_overrides"]:
            tid_txt = f"T{u['translator_title_id']}" if u.get("translator_title_id") is not None else "raw"
            cid_txt = f"chapter #{u['translator_chapter_id']}" if u.get("translator_chapter_id") is not None else "raw"
            lines.append(
                f"  [{tid_txt} / {cid_txt}] reason={u['reason']}: {u.get('chapter_number_raw')!r}"
                + (f" ({u.get('detail')})" if u.get("detail") else "")
            )
        lines.append("")
    if plan.get("conflicts"):
        lines.append("--- КОНФЛИКТЫ (остановка применения) ---")
        for c in plan["conflicts"]:
            lines.append("  " + json.dumps(c, ensure_ascii=False))
        lines.append("")

    lines.append("--- Отсутствующие файлы, на которые ссылается БД переводчика ---")
    if not plan.get("missing_files"):
        lines.append("  нет")
    else:
        lines.append(f"  всего: {len(plan['missing_files'])}")
        for g in audit.get("missing_files_by_chapter", []):
            lines.append(
                f"  глава {g['chapter_id']} [{g['kind']}, {g['reason']}]: {g['count']} шт."
            )
            for f in g["files"][:20]:
                lines.append(f"      {f}")
            if len(g["files"]) > 20:
                lines.append(f"      ... ещё {len(g['files']) - 20}")
    lines.append("")

    lines.append("--- Raw трекера ---")
    raw_entries = audit.get("legacy_raw", {}).get("entries", [])
    if not raw_entries:
        lines.append("  папок raw в data/raw не найдено")
    for e in raw_entries:
        lines.append(
            f"  {e['key']} -> tracker chapter #{e['tracker_chapter_id']} "
            f"({e['map_source']}, изображений={e['images']}, {_fmt_bytes(e['bytes'])}, манифест={e['has_manifest']})"
        )
    if plan.get("tracker_updates", {}).get("raw_updates"):
        for ru in plan["tracker_updates"]["raw_updates"]:
            lines.append(
                f"    raw перенос: {ru['source_dir']} -> {ru['new_raw_path']} "
                f"(страниц={ru['raw_pages']}, legacy remap={ru['remapped_from_legacy_path']})"
            )
    if plan.get("raw_not_found"):
        lines.append("  Raw не найден (поле не выдумывается):")
        for r in plan["raw_not_found"]:
            lines.append(f"    chapter #{r['tracker_chapter_id']} {r['label']}: {r['raw_path']}")
    if plan.get("raw_unknown"):
        lines.append("  Неопознанные raw-папки:")
        for r in plan["raw_unknown"]:
            lines.append(f"    {r['key']}: {r['reason']}")
    if plan.get("raw_already_migrated"):
        lines.append("  Уже перенесённые raw:")
        for r in plan["raw_already_migrated"]:
            lines.append(f"    chapter #{r['tracker_chapter_id']}: {r['raw_path']}")
    lines.append("")

    lines.append("--- Неучтённые/лишние элементы в старых папках (не переносятся) ---")
    if not plan.get("unowned"):
        lines.append("  нет")
    else:
        lines.append(f"  всего элементов: {len(plan['unowned'])}")
        for u in plan["unowned"]:
            scope = f"T{u['translator_title_id']}" if u.get("translator_title_id") is not None else u.get("scope")
            lines.append(
                f"  [{scope}] {u['kind']}: {u['path']} "
                f"(файлов={u['files']}, {_fmt_bytes(u['bytes'])})"
            )
    lines.append("")

    lines.append("--- Предупреждения ---")
    if not plan.get("warnings"):
        lines.append("  нет")
    else:
        for w in plan["warnings"][:100]:
            lines.append("  " + json.dumps(w, ensure_ascii=False))
        if len(plan["warnings"]) > 100:
            lines.append(f"  ... ещё {len(plan['warnings']) - 100}")
    lines.append("")

    if verification is not None:
        lines.append("--- Результаты применения и проверки ---")
        lines.append(json.dumps(verification, ensure_ascii=False, indent=2))
        lines.append("")
    else:
        if plan.get("mode") == "apply":
            lines.append("(Отчёт до применения; итоговый отчёт будет дополнен проверкой.)")
        else:
            lines.append("Режим DRY-RUN: база, библиотека и исходные папки не изменялись.")
            lines.append(f"План: {os.path.join(plan['backup_dir'], 'plan.json')}")
            lines.append(f"Аудит: {os.path.join(plan['backup_dir'], 'audit.json')}")
            lines.append(f"Шаблон overrides: {os.path.join(plan['backup_dir'], 'overrides.template.json')}")
        lines.append("")
    return "\n".join(lines)


def _fmt_bytes(n: int | float) -> str:
    n = float(n)
    for unit in ("Б", "КБ", "МБ", "ГБ", "ТБ"):
        if abs(n) < 1024 or unit == "ТБ":
            return f"{n:.1f} {unit}" if unit != "Б" else f"{int(n)} Б"
        n /= 1024
    return f"{n:.1f} ТБ"


# ---------------------------------------------------------------------------
# Применение (--apply)
# ---------------------------------------------------------------------------

def backup_sqlite(src: str | Path, dst: str | Path) -> None:
    p_makedirs(os.path.dirname(str(dst)))
    if p_exists(dst):
        os.remove(long_path(dst))
    src_conn = sqlite3.connect(str(src), timeout=30.0)
    dst_conn = sqlite3.connect(str(dst))
    try:
        src_conn.backup(dst_conn)
    finally:
        dst_conn.close()
        src_conn.close()


def copy_configs(backup_dir: Path) -> list[str]:
    candidates = [
        "manga_translator/.env",
        ".env",
        "alembic.ini",
        "pyproject.toml",
        "manga_translator/config.py",
        "manga_translator/database.py",
        "app/config.py",
        "app/settings.py",
        "app/models.py",
    ]
    copied = []
    for rel in candidates:
        src = PROJECT_ROOT / rel
        if src.exists():
            dst = backup_dir / "configs" / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied.append(rel)
    return copied


def run_alembic_upgrade(tracker_db: Path) -> None:
    try:
        from alembic import command
        from alembic.config import Config as AlembicConfig
    except Exception as exc:  # pragma: no cover
        raise MigrationError(f"Не удалось импортировать Alembic: {exc}") from exc
    cfg = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    url = "sqlite:///" + str(tracker_db).replace("\\", "/").replace("%", "%%")
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")


def is_sqlite_locked(db_path: Path) -> bool:
    try:
        conn = sqlite3.connect(str(db_path), timeout=1.0, isolation_level=None)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("ROLLBACK")
        finally:
            conn.close()
        return False
    except sqlite3.OperationalError:
        return True


def apply_translator_db(plan: dict[str, Any]) -> dict[str, Any]:
    db_path = Path(plan["translator_db"])
    conn = connect_rw(db_path)
    stats = {"titles_updated": 0, "chapters_updated": 0, "pages_updated": 0}
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            tcols = set(table_columns(conn, "titles"))
            ccols = set(table_columns(conn, "chapters"))
            if "uid" not in tcols:
                conn.execute("ALTER TABLE titles ADD COLUMN uid TEXT")
            if "uid" not in ccols:
                conn.execute("ALTER TABLE chapters ADD COLUMN uid TEXT")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_titles_uid ON titles(uid)")
            conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_chapters_uid ON chapters(uid)")

            for te in plan["titles"]:
                cur = conn.execute(
                    "UPDATE titles SET folder_path=?, uid=? WHERE id=?",
                    (te["new_folder"], te["series_uid"], te["translator_title_id"]),
                )
                if cur.rowcount != 1:
                    raise MigrationError(f"Не обновлён title id={te['translator_title_id']}")
                stats["titles_updated"] += 1
            for ce in plan["chapters"]:
                tcid = ce.get("translator_chapter_id")
                if tcid is None:
                    continue
                cur = conn.execute(
                    "UPDATE chapters SET folder_path=?, uid=? WHERE id=?",
                    (ce["new_translation_dir"], ce["chapter_uid"], tcid),
                )
                if cur.rowcount != 1:
                    raise MigrationError(f"Не обновлён chapter id={tcid}")
                stats["chapters_updated"] += 1
            for pu in plan["page_updates"]:
                cur = conn.execute(
                    "UPDATE pages SET file_path=?, clean_path=? WHERE id=?",
                    (pu["file_path_new"], pu["clean_path_new"], pu["page_id"]),
                )
                if cur.rowcount != 1:
                    raise MigrationError(f"Не обновлена page id={pu['page_id']}")
                stats["pages_updated"] += 1
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return stats


def apply_tracker_db(plan: dict[str, Any]) -> dict[str, Any]:
    if plan.get("skip_tracker"):
        return {"skipped": True}
    tracker_db = Path(plan["tracker_db"])
    run_alembic_upgrade(tracker_db)
    conn = connect_rw(tracker_db)
    stats = {
        "series_uid_updates": 0,
        "chapter_uid_updates": 0,
        "series_created": 0,
        "chapters_created": 0,
        "series_links_inserted": 0,
        "chapter_links_inserted": 0,
        "raw_updates": 0,
    }
    try:
        conn.execute("BEGIN IMMEDIATE")
        try:
            now = now_sql()
            td = plan["tracker_updates"]

            # UID существующих серий
            for su in td["series_uids"]:
                row = conn.execute("SELECT uid FROM series WHERE id=?", (su["series_id"],)).fetchone()
                if row is None:
                    raise MigrationError(f"Серия трекера id={su['series_id']} не найдена")
                if row["uid"] != su["uid"]:
                    conn.execute("UPDATE series SET uid=? WHERE id=?", (su["uid"], su["series_id"]))
                    stats["series_uid_updates"] += 1

            # Новые серии
            series_id_by_tid: dict[int, int] = {}
            for sl in td["series_links"]:
                if sl["tracker_series_id"] is not None:
                    series_id_by_tid[sl["translator_title_id"]] = sl["tracker_series_id"]
            for cs in td["created_series"]:
                row = conn.execute(
                    "SELECT id FROM series WHERE uid=? OR source_url=?",
                    (cs["series_uid"], cs["source_url"]),
                ).fetchone()
                if row is not None:
                    sid = row["id"]
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO series (
                            uid, title_original, title_ru, platform, source_url, cover_url,
                            description, notes, status, is_tracked, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?, ?)
                        """,
                        (
                            cs["series_uid"], cs["title_original"], cs["title_ru"],
                            cs["platform"], cs["source_url"], cs["status"],
                            int(cs["is_tracked"]), now, now,
                        ),
                    )
                    sid = cur.lastrowid
                    stats["series_created"] += 1
                series_id_by_tid[cs["translator_title_id"]] = sid

            # Связи серий
            for sl in td["series_links"]:
                sid = series_id_by_tid.get(sl["translator_title_id"])
                if sid is None:
                    raise MigrationError(f"Не разрешена серия для title {sl['translator_title_id']}")
                existing = conn.execute(
                    "SELECT * FROM series_links WHERE series_uid=? OR tracker_series_id=? OR translator_title_id=?",
                    (sl["series_uid"], sid, sl["translator_title_id"]),
                ).fetchone()
                if existing is not None:
                    if (existing["series_uid"] != sl["series_uid"]
                            or existing["tracker_series_id"] != sid
                            or existing["translator_title_id"] != sl["translator_title_id"]):
                        raise MigrationError(f"Конфликт series_links для title {sl['translator_title_id']}")
                    continue
                conn.execute(
                    "INSERT INTO series_links (series_uid, tracker_series_id, translator_title_id) VALUES (?, ?, ?)",
                    (sl["series_uid"], sid, sl["translator_title_id"]),
                )
                stats["series_links_inserted"] += 1

            # UID существующих глав
            for cu in td["chapter_uids"]:
                row = conn.execute("SELECT uid FROM chapters WHERE id=?", (cu["chapter_id"],)).fetchone()
                if row is None:
                    raise MigrationError(f"Глава трекера id={cu['chapter_id']} не найдена")
                if row["uid"] != cu["uid"]:
                    conn.execute("UPDATE chapters SET uid=? WHERE id=?", (cu["uid"], cu["chapter_id"]))
                    stats["chapter_uid_updates"] += 1

            # Новые главы трекера
            chapter_id_by_tcid: dict[int, int] = {}
            for cl in td["chapter_links"]:
                if cl["tracker_chapter_id"] is not None:
                    chapter_id_by_tcid[cl["translator_chapter_id"]] = cl["tracker_chapter_id"]
            for cc in td["created_chapters"]:
                row = conn.execute("SELECT id FROM chapters WHERE uid=?", (cc["chapter_uid"],)).fetchone()
                if row is not None:
                    ch_id = row["id"]
                else:
                    sid = series_id_by_tid.get(cc["translator_title_id"])
                    if sid is None:
                        sid = cc.get("tracker_series_id")
                    if sid is None:
                        raise MigrationError(f"Не разрешена серия для новой главы {cc['translator_chapter_id']}")
                    number = float(Decimal(str(cc["number"]))) if cc.get("number") is not None else None
                    label = str(cc["label"] or cc.get("number") or "special")[:500]
                    kind = str(cc["kind"] or "regular")
                    existing_dup = None
                    if number is not None:
                        existing_dup = conn.execute(
                            "SELECT id FROM chapters WHERE series_id=? AND kind=? AND number IS ?",
                            (sid, kind, number),
                        ).fetchone()
                    if existing_dup is not None:
                        raise MigrationError(
                            f"Конфликт: глава трекера уже существует series={sid} kind={kind} number={number}"
                        )
                    cur = conn.execute(
                        """
                        INSERT INTO chapters (
                            uid, series_id, external_id, number, label, title, kind, official_url,
                            released, released_at, first_seen_at, downloaded, downloaded_at,
                            translated, translated_at, published, published_at, published_note,
                            access_status, raw_status, raw_path, raw_pages, raw_downloaded_at,
                            raw_source, raw_error, created_at, updated_at
                        ) VALUES (
                            ?, ?, NULL, ?, ?, NULL, ?, NULL,
                            1, NULL, ?, 0, NULL,
                            0, NULL, 0, NULL, NULL,
                            'unknown', 'none', NULL, NULL, NULL,
                            NULL, NULL, ?, ?
                        )
                        """,
                        (cc["chapter_uid"], sid, number, label, kind, now, now, now),
                    )
                    ch_id = cur.lastrowid
                    stats["chapters_created"] += 1
                chapter_id_by_tcid[cc["translator_chapter_id"]] = ch_id

            # Связи глав
            for cl in td["chapter_links"]:
                ch_id = chapter_id_by_tcid.get(cl["translator_chapter_id"])
                if ch_id is None:
                    # возможна ситуация, когда связь уже была в БД
                    row = conn.execute(
                        "SELECT tracker_chapter_id FROM chapter_links WHERE chapter_uid=?",
                        (cl["chapter_uid"],),
                    ).fetchone()
                    if row is not None:
                        ch_id = row["tracker_chapter_id"]
                    else:
                        raise MigrationError(f"Не разрешена глава трекера для translator chapter {cl['translator_chapter_id']}")
                existing = conn.execute(
                    "SELECT * FROM chapter_links WHERE chapter_uid=? OR tracker_chapter_id=? OR translator_chapter_id=?",
                    (cl["chapter_uid"], ch_id, cl["translator_chapter_id"]),
                ).fetchone()
                if existing is not None:
                    if (existing["chapter_uid"] != cl["chapter_uid"]
                            or existing["tracker_chapter_id"] != ch_id
                            or existing["translator_chapter_id"] != cl["translator_chapter_id"]
                            or existing["series_uid"] != cl["series_uid"]):
                        raise MigrationError(f"Конфликт chapter_links для chapter_uid={cl['chapter_uid']}")
                    continue
                conn.execute(
                    """
                    INSERT INTO chapter_links (chapter_uid, series_uid, tracker_chapter_id, translator_chapter_id)
                    VALUES (?, ?, ?, ?)
                    """,
                    (cl["chapter_uid"], cl["series_uid"], ch_id, cl["translator_chapter_id"]),
                )
                stats["chapter_links_inserted"] += 1

            # Raw-поля трекера
            for ru in td.get("raw_updates", []):
                row = conn.execute(
                    "SELECT raw_path, raw_pages, raw_status FROM chapters WHERE id=?",
                    (ru["tracker_chapter_id"],),
                ).fetchone()
                if row is None:
                    raise MigrationError(f"Глава трекера id={ru['tracker_chapter_id']} не найдена")
                if (row["raw_path"] != ru["new_raw_path"]
                        or row["raw_pages"] != ru["raw_pages"]
                        or row["raw_status"] != ru["raw_status"]):
                    conn.execute(
                        "UPDATE chapters SET raw_path=?, raw_pages=?, raw_status=?, updated_at=? WHERE id=?",
                        (ru["new_raw_path"], ru["raw_pages"], ru["raw_status"], now, ru["tracker_chapter_id"]),
                    )
                    stats["raw_updates"] += 1
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()
    return stats


def build_sidecar_contents(plan: dict[str, Any], chapter_tracker_ids: dict[int, int], series_ids: dict[int, int]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    library_root = Path(plan["library_root"])
    chapters_by_uid = {ce["chapter_uid"]: ce for ce in plan["chapters"]}
    series_by_uid = {te["series_uid"]: te for te in plan["titles"]}
    series_contents: dict[str, dict[str, Any]] = {}
    for sc in plan["sidecars"]["series"]:
        te = series_by_uid.get(sc["uid"])
        if te is None:
            continue
        sid = series_ids.get(te["translator_title_id"], te.get("tracker_series_id"))
        series_contents[sc["path"]] = {
            "schema_version": 1,
            "uid": te["series_uid"],
            "translator_title_id": te["translator_title_id"],
            "tracker_series_id": sid,
            "name": te["name"],
            "slug": te["slug"],
            "generated_at": now_iso(),
        }
    chapter_contents: dict[str, dict[str, Any]] = {}
    for sc in plan["sidecars"]["chapters"]:
        ce = chapters_by_uid.get(sc["uid"])
        if ce is None:
            continue
        new_dir = Path(ce["new_chapter_dir"])
        stages = {}
        for stage in STAGES:
            stage_dir = new_dir / stage
            if stage == "translation":
                stages[stage] = p_isdir(new_dir / "translation")
            else:
                stages[stage] = p_isdir(stage_dir) and len(scan_tree(stage_dir)) > 0
        trans_dir = new_dir / "translation"
        tp = {
            "input_pages": 0,
            "clean": p_isdir(trans_dir / "clean"),
            "clean_files": len(scan_tree(trans_dir / "clean")) if p_isdir(trans_dir / "clean") else 0,
            "translated": p_isdir(trans_dir / "translated"),
            "translated_files": len(scan_tree(trans_dir / "translated")) if p_isdir(trans_dir / "translated") else 0,
            "json_files": 0,
        }
        if p_isdir(trans_dir):
            for f in scan_tree(trans_dir):
                if os.sep not in f["rel"] and os.path.splitext(f["rel"])[1].lower() == ".json":
                    tp["json_files"] += 1
                if os.sep not in f["rel"] and os.path.splitext(f["rel"])[1].lower() in IMAGE_EXTS:
                    tp["input_pages"] += 1
        if ce.get("translator_chapter_id") is not None:
            tracker_ch_id = chapter_tracker_ids.get(ce["translator_chapter_id"], ce.get("tracker_chapter_id"))
        else:
            tracker_ch_id = ce.get("tracker_chapter_id")
        number_val: Any = None
        if ce.get("number") is not None:
            try:
                d = Decimal(str(ce["number"]))
                number_val = int(d) if d == d.to_integral_value() else float(d)
            except InvalidOperation:
                number_val = None
        chapter_contents[sc["path"]] = {
            "schema_version": 1,
            "uid": ce["chapter_uid"],
            "series_uid": ce["series_uid"],
            "translator_title_id": ce.get("translator_title_id"),
            "translator_chapter_id": ce.get("translator_chapter_id"),
            "tracker_series_id": ce.get("tracker_series_id"),
            "tracker_chapter_id": tracker_ch_id,
            "number": number_val,
            "kind": ce.get("kind"),
            "label": ce.get("label"),
            "chapter_number_raw": ce.get("chapter_number_raw"),
            "slug": ce.get("slug"),
            "stages": stages,
            "translation": tp if ce.get("has_translation") else None,
            "generated_at": now_iso(),
        }
    return series_contents, chapter_contents


def create_sidecars(plan: dict[str, Any], chapter_tracker_ids: dict[int, int], series_ids: dict[int, int]) -> dict[str, Any]:
    library_root = Path(plan["library_root"])
    tmp_dir = library_root / ".tmp"
    series_contents, chapter_contents = build_sidecar_contents(plan, chapter_tracker_ids, series_ids)
    created = kept = 0
    for group, contents in (("series", series_contents), ("chapters", chapter_contents)):
        for sc in plan["sidecars"][group]:
            path = sc["path"]
            if sc["status"] == "existing_ok" and p_exists(path):
                try:
                    existing = read_json(path)
                    if isinstance(existing, dict) and existing.get("uid") == sc["uid"]:
                        kept += 1
                        continue
                except Exception:
                    pass
                raise MigrationError(f"Sidecar существует и не совпадает: {path}")
            if p_exists(path):
                try:
                    existing = read_json(path)
                    if isinstance(existing, dict) and existing.get("uid") == sc["uid"]:
                        kept += 1
                        continue
                except Exception as exc:
                    raise MigrationError(f"Повреждённый sidecar {path}: {exc}") from exc
                raise MigrationError(f"Конфликт sidecar {path}")
            write_json(path, contents[path], tmp_dir=tmp_dir)
            created += 1
    return {"created": created, "kept_existing": kept}


def cleanup_old_empty_dirs(plan: dict[str, Any]) -> dict[str, Any]:
    library_root = Path(plan["library_root"])
    candidates: set[str] = set()
    stop_dirs: set[str] = set()
    if plan.get("source_base"):
        stop_dirs.add(norm_key(plan["source_base"]))
    for te in plan["titles"]:
        if not te.get("already_migrated"):
            candidates.add(te["old_folder"])
        if not te.get("already_migrated"):
            # поднимаемся не выше source_base
            p = Path(te["old_folder"]).parent
            while p != p.parent:
                if plan.get("source_base") and not is_within(p, plan["source_base"]):
                    break
                candidates.add(str(p))
                if norm_key(p) == norm_key(plan["source_base"]):
                    break
                p = p.parent
    for ce in plan["chapters"]:
        if ce.get("old_folder") and not ce.get("already_migrated"):
            old_folder = ce["old_folder"]
            candidates.add(old_folder)
            # пустые подпапки внутри старой папки главы (clean/, translated/, вложенные и т.п.)
            if p_isdir(old_folder):
                for rel_dir in scan_dirs(old_folder):
                    candidates.add(os.path.join(old_folder, rel_dir))
            p = Path(ce["old_folder"]).parent
            while p != p.parent:
                if plan.get("source_base") and not is_within(p, plan["source_base"]):
                    break
                candidates.add(str(p))
                if norm_key(p) == norm_key(plan["source_base"]):
                    break
                p = p.parent
    for ru in plan["tracker_updates"].get("raw_updates", []):
        src = ru["source_dir"]
        candidates.add(src)
        p = Path(src).parent
        raw_root = str(DEFAULT_DATA_DIR / "raw")
        while p != p.parent:
            if norm_key(p) == norm_key(raw_root):
                candidates.add(str(p))
                break
            if not is_within(p, raw_root):
                break
            candidates.add(str(p))
            p = p.parent
    removed = []
    # сначала самые глубокие
    for d in sorted(candidates, key=lambda x: len(Path(x).parts), reverse=True):
        if norm_key(d) in stop_dirs and norm_key(d) == norm_key(plan.get("source_base") or ""):
            continue
        try:
            if p_rmdir_if_empty(d):
                removed.append(d)
        except OSError:
            pass
    # что осталось в старых папках
    leftovers = []
    roots = [te["old_folder"] for te in plan["titles"] if not te.get("already_migrated") and p_isdir(te["old_folder"])]
    raw_root = DEFAULT_DATA_DIR / "raw"
    if p_isdir(raw_root):
        roots.append(str(raw_root))
    for root in roots:
        for f in scan_tree(root):
            leftovers.append(f["abs"])
    return {"removed_empty_dirs": removed, "leftover_old_files": leftovers}


def verify_after_apply(plan: dict[str, Any], backup_dir: Path, apply_stats: dict[str, Any]) -> dict[str, Any]:
    library_root = Path(plan["library_root"])
    tracker_db = Path(plan["tracker_db"])
    translator_db = Path(plan["translator_db"])
    errors: list[str] = []
    warnings: list[str] = []

    # 1. Целостность БД
    db_checks = {}
    for name, dbp in (("translator", translator_db), ("tracker", tracker_db)):
        conn = connect_ro(dbp)
        try:
            integ = [r[0] for r in conn.execute("PRAGMA integrity_check")]
            fk = [tuple(r) for r in conn.execute("PRAGMA foreign_key_check")]
            db_checks[name] = {"integrity": integ, "foreign_key_violations": len(fk)}
            if integ != ["ok"]:
                errors.append(f"{name}: integrity_check={integ}")
            if fk:
                errors.append(f"{name}: foreign_key_check вернул {len(fk)} строк")
            if name == "translator":
                counts_after = {
                    "titles": conn.execute("SELECT COUNT(*) FROM titles").fetchone()[0],
                    "chapters": conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
                    "pages": conn.execute("SELECT COUNT(*) FROM pages").fetchone()[0],
                    "text_blocks": conn.execute("SELECT COUNT(*) FROM text_blocks").fetchone()[0],
                    "glossary": conn.execute("SELECT COUNT(*) FROM glossary").fetchone()[0],
                }
            else:
                counts_after = {
                    "series": conn.execute("SELECT COUNT(*) FROM series").fetchone()[0],
                    "chapters": conn.execute("SELECT COUNT(*) FROM chapters").fetchone()[0],
                    "series_links": conn.execute("SELECT COUNT(*) FROM series_links").fetchone()[0],
                    "chapter_links": conn.execute("SELECT COUNT(*) FROM chapter_links").fetchone()[0],
                    "stage_states": conn.execute("SELECT COUNT(*) FROM stage_states").fetchone()[0],
                }
                db_checks["tracker_counts_after"] = counts_after
                continue
            db_checks["translator_counts_after"] = counts_after
        finally:
            conn.close()
    tr_before = plan["counts_before"]["translator"]
    tr_after = db_checks["translator_counts_after"]
    for k, v in tr_before.items():
        if tr_after.get(k, 0) != v:
            errors.append(f"translator count {k}: было {v}, стало {tr_after.get(k)}")
    tk_before = plan["counts_before"]["tracker"]
    tk_after = db_checks["tracker_counts_after"]
    if tk_after["series"] < tk_before["series"]:
        errors.append("tracker series count decreased")
    if tk_after["chapters"] < tk_before["chapters"]:
        errors.append("tracker chapters count decreased")
    expected_new_series = len(plan["tracker_updates"]["created_series"])
    expected_new_chapters = len(plan["tracker_updates"]["created_chapters"])
    if tk_after["series"] != tk_before["series"] + expected_new_series:
        errors.append(
            f"tracker series count {tk_after['series']} != {tk_before['series']}+{expected_new_series}"
        )
    if tk_after["chapters"] != tk_before["chapters"] + expected_new_chapters:
        errors.append(
            f"tracker chapters count {tk_after['chapters']} != {tk_before['chapters']}+{expected_new_chapters}"
        )

    # 2. Проверка перемещений и инвентаря
    move_ok = 0
    move_errors = []
    expected_inventory: dict[str, int] = {}
    total_library_bytes = 0
    # Уже мигрированные главы/raw при повторном запуске тоже входят в инвентарь библиотеки
    for ce in plan["chapters"]:
        if ce.get("already_migrated") and ce.get("new_translation_dir"):
            for f in scan_tree(ce["new_translation_dir"]):
                rel = path_rel(f["abs"], library_root)
                expected_inventory[norm_key(rel)] = f["size"]
                total_library_bytes += f["size"]
    for ra in plan.get("raw_already_migrated", []):
        if ra.get("raw_path") and p_isdir(ra["raw_path"]):
            for f in scan_tree(ra["raw_path"]):
                rel = path_rel(f["abs"], library_root)
                expected_inventory[norm_key(rel)] = f["size"]
                total_library_bytes += f["size"]
    for m in plan["moves"]:
        src, dst, size = m["source"], m["dest"], int(m["size"])
        if not p_exists(dst):
            move_errors.append(f"нет цели: {dst}")
            continue
        if p_stat(dst).st_size != size:
            move_errors.append(f"размер не совпал: {dst}")
            continue
        if p_exists(src):
            move_errors.append(f"исходник ещё существует: {src}")
            continue
        if m.get("sha256"):
            try:
                if sha256_file(dst) != m["sha256"]:
                    move_errors.append(f"sha256 не совпал: {dst}")
                    continue
            except OSError as exc:
                move_errors.append(f"ошибка sha256 {dst}: {exc}")
                continue
        move_ok += 1
        if m["kind"] in ("translation", "raw"):
            rel = path_rel(dst, library_root)
            expected_inventory[norm_key(rel)] = size
            total_library_bytes += size
    if move_errors:
        errors.extend(move_errors[:50])
        if len(move_errors) > 50:
            errors.append(f"... ещё {len(move_errors) - 50} ошибок перемещения")

    sidecar_paths = {norm_key(sc["path"]) for sc in plan["sidecars"]["series"] + plan["sidecars"]["chapters"]}
    actual_inventory: dict[str, int] = {}
    actual_bytes = 0
    for f in scan_tree(library_root):
        fk = norm_key(f["abs"])
        if fk in sidecar_paths:
            continue
        rel = path_rel(f["abs"], library_root)
        if rel.split(os.sep)[0] == ".tmp":
            continue
        actual_inventory[norm_key(rel)] = f["size"]
        actual_bytes += f["size"]
    # Если были уже перенесённые/уже мигрированные главы, добавляем их в ожидаемый инвентарь
    # (для свежего применения это не нужно, но повышает устойчивость к повторному запуску).
    if actual_inventory != expected_inventory:
        only_expected = sorted(set(expected_inventory) - set(actual_inventory))
        only_actual = sorted(set(actual_inventory) - set(expected_inventory))
        size_diff = sorted(
            k for k in set(expected_inventory) & set(actual_inventory)
            if expected_inventory[k] != actual_inventory[k]
        )
        if only_expected or only_actual or size_diff:
            errors.append(
                f"Инвентарь библиотеки не совпал: отсутствуют={len(only_expected)}, "
                f"лишние={len(only_actual)}, размеры={len(size_diff)}"
            )
            warnings.append("Примеры расхождений инвентаря: " + json.dumps({
                "only_expected": only_expected[:5], "only_actual": only_actual[:5], "size_diff": size_diff[:5]
            }, ensure_ascii=False))
    if actual_bytes != total_library_bytes:
        errors.append(f"Суммарные байты библиотеки {actual_bytes} != перемещено {total_library_bytes}")

    # 3. Проверка путей в БД
    old_source_base = plan.get("source_base")
    missing_expected_new = {
        norm_key(m["new_path"]): m for m in plan.get("missing_files", []) if m.get("new_path")
    }
    conn = connect_ro(translator_db)
    try:
        path_checks = {"titles_outside": 0, "chapters_outside": 0, "pages_outside": 0,
                       "old_prefix_left": [], "missing_as_expected": 0, "missing_unexpected": []}
        for row in conn.execute("SELECT id, folder_path FROM titles"):
            fp = row["folder_path"]
            if not is_within(fp, library_root):
                path_checks["titles_outside"] += 1
                errors.append(f"titles.folder_path вне библиотеки: id={row['id']} {fp}")
            if old_source_base and old_source_base != str(library_root) and is_within(fp, old_source_base):
                path_checks["old_prefix_left"].append(("titles", row["id"], fp))
            if not p_isdir(fp):
                errors.append(f"titles.folder_path не существует: id={row['id']} {fp}")
        for row in conn.execute("SELECT id, folder_path FROM chapters"):
            fp = row["folder_path"]
            if not is_within(fp, library_root):
                path_checks["chapters_outside"] += 1
                errors.append(f"chapters.folder_path вне библиотеки: id={row['id']} {fp}")
            if old_source_base and old_source_base != str(library_root) and is_within(fp, old_source_base):
                path_checks["old_prefix_left"].append(("chapters", row["id"], fp))
            if not p_isdir(fp):
                # папка translation главы должна существовать даже для пустой/отсутствующей старой главы
                if not p_exists(fp):
                    errors.append(f"chapters.folder_path не существует: id={row['id']} {fp}")
        for row in conn.execute("SELECT id, file_path, clean_path FROM pages"):
            for field in ("file_path", "clean_path"):
                val = row[field]
                if val is None:
                    continue
                if not is_within(val, library_root):
                    path_checks["pages_outside"] += 1
                    errors.append(f"pages.{field} вне библиотеки: id={row['id']} {val}")
                if old_source_base and old_source_base != str(library_root) and is_within(val, old_source_base):
                    path_checks["old_prefix_left"].append(("pages", row["id"], val))
                nk = norm_key(val)
                if p_exists(val):
                    continue
                if nk in missing_expected_new:
                    path_checks["missing_as_expected"] += 1
                else:
                    path_checks["missing_unexpected"].append((row["id"], field, val))
                    errors.append(f"Неожиданно отсутствует pages.{field}: id={row['id']} {val}")
        if path_checks["old_prefix_left"]:
            errors.append(f"Остались старые пути ({len(path_checks['old_prefix_left'])})")
        if path_checks["titles_outside"] or path_checks["chapters_outside"] or path_checks["pages_outside"]:
            errors.append("Есть пути вне <LIBRARY_ROOT>")
    finally:
        conn.close()

    # 4. Проверка raw-путей трекера
    tracker_raw_checks = {"raw_updates": len(plan["tracker_updates"].get("raw_updates", [])), "ok": 0, "errors": []}
    conn = connect_ro(tracker_db)
    try:
        for ru in plan["tracker_updates"].get("raw_updates", []):
            row = conn.execute("SELECT raw_path, raw_pages, raw_status FROM chapters WHERE id=?", (ru["tracker_chapter_id"],)).fetchone()
            if row is None:
                tracker_raw_checks["errors"].append(f"chapter {ru['tracker_chapter_id']} missing")
                continue
            rp = row["raw_path"]
            if rp != ru["new_raw_path"] or not p_isdir(rp) or not is_within(rp, library_root):
                tracker_raw_checks["errors"].append(f"chapter {ru['tracker_chapter_id']} raw_path={rp}")
                continue
            img_count = len([f for f in scan_tree(rp) if os.path.splitext(f["rel"])[1].lower() in IMAGE_EXTS])
            if img_count != row["raw_pages"]:
                tracker_raw_checks["errors"].append(
                    f"chapter {ru['tracker_chapter_id']} raw_pages={row['raw_pages']} actual={img_count}"
                )
                continue
            tracker_raw_checks["ok"] += 1
        # Проверка, что все raw_path внутри библиотеки (кроме заведомо неразрешённых)
        not_found_ids = {int(r["tracker_chapter_id"]) for r in plan.get("raw_not_found", [])}
        for row in conn.execute("SELECT id, raw_path FROM chapters WHERE raw_path IS NOT NULL"):
            if row["id"] in not_found_ids:
                continue
            if not is_within(row["raw_path"], library_root):
                tracker_raw_checks["errors"].append(
                    f"raw_path вне библиотеки: chapter {row['id']} {row['raw_path']}"
                )
        if tracker_raw_checks["errors"]:
            errors.extend(tracker_raw_checks["errors"][:20])
    finally:
        conn.close()

    # 5. Sidecar проверка
    sidecar_check = {"total": 0, "present": 0, "missing": []}
    for group in ("series", "chapters"):
        for sc in plan["sidecars"][group]:
            sidecar_check["total"] += 1
            if p_isfile(sc["path"]):
                try:
                    obj = read_json(sc["path"])
                    if isinstance(obj, dict) and obj.get("uid") == sc["uid"]:
                        sidecar_check["present"] += 1
                    else:
                        sidecar_check["missing"].append(sc["path"])
                except Exception:
                    sidecar_check["missing"].append(sc["path"])
            else:
                sidecar_check["missing"].append(sc["path"])
    if sidecar_check["missing"]:
        errors.append(f"Отсутствуют/неверны sidecar: {len(sidecar_check['missing'])}")

    verification = {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
        "apply_stats": apply_stats,
        "db": db_checks,
        "moves_ok": move_ok,
        "moves_total": len(plan["moves"]),
        "library_inventory": {
            "files": len(actual_inventory),
            "bytes": actual_bytes,
            "expected_files": len(expected_inventory),
            "expected_bytes": total_library_bytes,
        },
        "translator_paths": path_checks,
        "tracker_raw": tracker_raw_checks,
        "sidecars": sidecar_check,
    }
    return verification


def append_journal(journal_path: Path, record: dict[str, Any]) -> None:
    with open(long_path(journal_path), "a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def run_apply(plan: dict[str, Any], backup_dir: Path, report_text_before: str) -> int:
    if plan.get("conflicts") or plan.get("unresolved_overrides"):
        print("Применение остановлено: есть конфликты или неразрешённые ручные соответствия.", file=sys.stderr)
        print(f"См. отчёт: {backup_dir / 'report.txt'}", file=sys.stderr)
        return 2
    library_root = Path(plan["library_root"])
    tracker_db = Path(plan["tracker_db"])
    translator_db = Path(plan["translator_db"])

    # Проверка доступности БД (приложения должны быть остановлены)
    for label, dbp in (("tracker", tracker_db), ("translator", translator_db)):
        if not p_isfile(dbp):
            raise MigrationError(f"БД {label} не найдена: {dbp}")
        if is_sqlite_locked(dbp):
            raise MigrationError(f"БД {label} заблокирована — остановите приложение перед --apply: {dbp}")

    # Свободное место: при переносе на другой том нужно место под копию
    if plan.get("same_volume") is False:
        need = sum(int(m["size"]) for m in plan["moves"] if m["status"] == "planned")
        usage = shutil.disk_usage(str(library_root.anchor or library_root))
        if usage.free < need * 1.05:
            raise MigrationError(
                f"Недостаточно места на целевом томе: нужно ~{need} байт, свободно {usage.free}"
            )

    # Бэкап
    p_makedirs(backup_dir)
    write_json(backup_dir / "plan.json", plan)
    # audit.json уже записан ранее при построении плана; на всякий случай сохраняем report до применения
    (backup_dir / "report.txt").write_text(report_text_before, encoding="utf-8", newline="\n")
    already_backup_done = (backup_dir / "backup_manifest.json").exists()
    if not already_backup_done:
        for dbp in (tracker_db, translator_db):
            backup_sqlite(dbp, backup_dir / dbp.name)
        copied = copy_configs(backup_dir)
        for name in (tracker_db.name, translator_db.name):
            bconn = sqlite3.connect(str(backup_dir / name))
            try:
                check = [r[0] for r in bconn.execute("PRAGMA integrity_check")]
            finally:
                bconn.close()
            if check != ["ok"]:
                raise MigrationError(f"Бэкап {name} не прошёл integrity_check: {check}")
        write_json(backup_dir / "backup_manifest.json", {
            "created_at": now_iso(),
            "tracker_db": str(tracker_db),
            "translator_db": str(translator_db),
            "tracker_backup": str(backup_dir / tracker_db.name),
            "translator_backup": str(backup_dir / translator_db.name),
            "configs_copied": copied,
        })
    journal_path = backup_dir / "journal.jsonl"
    if not journal_path.exists():
        journal_path.write_text("", encoding="utf-8")

    apply_stats: dict[str, Any] = {}
    try:
        # Файлы: сначала более глубокие папки (вложенные главы), затем родители.
        p_makedirs(library_root / ".tmp")
        moves_sorted = sorted(
            plan["moves"],
            key=lambda m: (-int(m.get("depth", 0)), m["source"].lower(), m["kind"], m["dest"].lower()),
        )
        moved_count = 0
        for m in moves_sorted:
            src, dst = m["source"], m["dest"]
            if m["status"] == "already_moved_resume":
                if not p_exists(dst) or p_stat(dst).st_size != int(m["size"]):
                    raise MigrationError(f"Не найден уже перенесённый файл при возобновлении: {dst}")
                continue
            if not p_exists(src):
                if p_exists(dst) and p_stat(dst).st_size == int(m["size"]):
                    append_journal(journal_path, {
                        "event": "move_already_done", "source": src, "dest": dst,
                        "kind": m["kind"], "size": int(m["size"]), "at": now_iso(),
                    })
                    continue
                raise MigrationError(f"Исходный файл исчез, а целевой не найден: {src} -> {dst}")
            if p_exists(dst):
                raise MigrationError(f"Целевой файл уже существует (конфликт): {dst}")
            method = move_file(src, dst)
            if p_stat(dst).st_size != int(m["size"]):
                raise MigrationError(f"Размер после перемещения не совпал: {dst}")
            if m.get("sha256") and sha256_file(dst) != m["sha256"]:
                raise MigrationError(f"SHA-256 после перемещения не совпал: {dst}")
            append_journal(journal_path, {
                "event": "moved", "source": src, "dest": dst, "kind": m["kind"],
                "size": int(m["size"]), "sha256": m.get("sha256"), "method": method,
                "at": now_iso(),
            })
            moved_count += 1
        # Папка translation/ создаётся для каждой главы переводчика (даже пустой/без файлов)
        for ce in plan["chapters"]:
            if ce.get("translator_chapter_id") is not None:
                p_makedirs(ce["new_translation_dir"])
            if ce.get("has_translation") is False and ce.get("new_chapter_dir"):
                p_makedirs(ce["new_chapter_dir"])
        apply_stats["files_moved"] = moved_count
    except Exception as exc:
        apply_failure = {
            "ok": False,
            "stage": "files",
            "error": str(exc),
            "journal": str(journal_path),
        }
        write_json(backup_dir / "verification.json", apply_failure)
        final_report = report_text_before + "\n\n--- ОШИБКА ПРИМЕНЕНИЯ (файлы) ---\n" + json.dumps(apply_failure, ensure_ascii=False, indent=2)
        (backup_dir / "report.txt").write_text(final_report, encoding="utf-8", newline="\n")
        raise MigrationError(f"Ошибка на этапе перемещения файлов: {exc}") from exc

    try:
        apply_stats["tracker"] = apply_tracker_db(plan)
        apply_stats["translator"] = apply_translator_db(plan)
    except Exception as exc:
        failure = {"ok": False, "stage": "db", "error": str(exc)}
        write_json(backup_dir / "verification.json", failure)
        final_report = report_text_before + "\n\n--- ОШИБКА ПРИМЕНЕНИЯ (БД) ---\n" + json.dumps(failure, ensure_ascii=False, indent=2)
        (backup_dir / "report.txt").write_text(final_report, encoding="utf-8", newline="\n")
        raise MigrationError(f"Ошибка на этапе обновления БД: {exc}") from exc

    # Разрешение id для sidecar-файлов
    chapter_tracker_ids: dict[int, int] = {}
    for cl in plan["tracker_updates"]["chapter_links"]:
        if cl.get("tracker_chapter_id") is not None:
            chapter_tracker_ids[cl["translator_chapter_id"]] = int(cl["tracker_chapter_id"])
    series_ids: dict[int, int] = {}
    for sl in plan["tracker_updates"]["series_links"]:
        if sl.get("tracker_series_id") is not None:
            series_ids[sl["translator_title_id"]] = int(sl["tracker_series_id"])
    # Если были созданы новые серии/главы, читаем их id из БД по uid
    if not plan.get("skip_tracker"):
        conn = connect_ro(tracker_db)
        try:
            for te in plan["titles"]:
                row = conn.execute("SELECT id FROM series WHERE uid=?", (te["series_uid"],)).fetchone()
                if row is not None:
                    series_ids[te["translator_title_id"]] = row["id"]
            for cl in plan["tracker_updates"]["chapter_links"]:
                row = conn.execute("SELECT id FROM chapters WHERE uid=?", (cl["chapter_uid"],)).fetchone()
                if row is not None:
                    chapter_tracker_ids[cl["translator_chapter_id"]] = row["id"]
        finally:
            conn.close()

    try:
        apply_stats["sidecars"] = create_sidecars(plan, chapter_tracker_ids, series_ids)
    except Exception as exc:
        failure = {"ok": False, "stage": "sidecars", "error": str(exc)}
        write_json(backup_dir / "verification.json", failure)
        final_report = report_text_before + "\n\n--- ОШИБКА ПРИМЕНЕНИЯ (sidecar) ---\n" + json.dumps(failure, ensure_ascii=False, indent=2)
        (backup_dir / "report.txt").write_text(final_report, encoding="utf-8", newline="\n")
        raise MigrationError(f"Ошибка на этапе sidecar: {exc}") from exc

    # Очистка пустых старых каталогов после проверки перемещений
    try:
        cleanup_result = cleanup_old_empty_dirs(plan)
        apply_stats["cleanup"] = cleanup_result
    except Exception as exc:
        apply_stats["cleanup"] = {"error": str(exc)}

    verification = verify_after_apply(plan, backup_dir, apply_stats)
    write_json(backup_dir / "verification.json", verification)
    plan_after = dict(plan)
    plan_after["mode"] = "apply"
    final_report = render_report(plan_after, read_json(backup_dir / "audit.json"), verification)
    (backup_dir / "report.txt").write_text(final_report, encoding="utf-8", newline="\n")
    write_json(backup_dir / "plan.json", plan)
    print()
    print(final_report)
    return 0 if verification["ok"] else 3


# ---------------------------------------------------------------------------
# Откат
# ---------------------------------------------------------------------------

def restore_sqlite(backup_file: Path, live_db: Path) -> None:
    if not p_isfile(backup_file):
        raise MigrationError(f"Файл бэкапа не найден: {backup_file}")
    src = sqlite3.connect(str(backup_file))
    dst = sqlite3.connect(str(live_db), timeout=30.0)
    try:
        src.backup(dst)
        dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    finally:
        dst.close()
        src.close()


def run_rollback(backup_dir: Path, library_root: str | None) -> int:
    plan_path = backup_dir / "plan.json"
    if not p_isfile(plan_path):
        raise MigrationError(f"Не найден plan.json в {backup_dir}")
    plan = read_json(plan_path)
    root = Path(library_root) if library_root else Path(plan["library_root"])
    tracker_db = Path(plan["tracker_db"])
    translator_db = Path(plan["translator_db"])
    backup_manifest = read_json(backup_dir / "backup_manifest.json") if p_isfile(backup_dir / "backup_manifest.json") else {}
    report: list[str] = [f"ROLLBACK из {backup_dir}", f"Время: {now_iso()}", ""]
    # Проверяем блокировку
    for label, dbp in (("tracker", tracker_db), ("translator", translator_db)):
        if is_sqlite_locked(dbp):
            raise MigrationError(f"БД {label} заблокирована — остановите приложение перед откатом")

    # 1. Восстановление БД из бэкапа
    for dbp in (tracker_db, translator_db):
        bfile = backup_dir / dbp.name
        if p_isfile(bfile):
            restore_sqlite(bfile, dbp)
            report.append(f"БД восстановлена: {dbp} <- {bfile}")
        else:
            report.append(f"ВНИМАНИЕ: бэкап не найден для {dbp}")
    # 2. Обратные перемещения
    journal_path = backup_dir / "journal.jsonl"
    records: list[dict[str, Any]] = []
    if p_isfile(journal_path):
        for line in Path(journal_path).read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except json.JSONDecodeError:
                continue
            if obj.get("event") == "moved":
                records.append(obj)
    if not records:
        # fallback: все planned moves из плана
        records = [
            {"source": m["source"], "dest": m["dest"], "kind": m["kind"], "size": m["size"]}
            for m in plan.get("moves", []) if m.get("status") == "planned"
        ]
    moved_back = 0
    errors: list[str] = []
    for rec in reversed(records):
        src, dst = rec["source"], rec["dest"]
        if not p_exists(dst):
            if p_exists(src):
                continue
            errors.append(f"нет ни цели, ни исходника: {src} <-> {dst}")
            continue
        if p_exists(src):
            errors.append(f"конфликт при откате (исходник уже существует): {src}")
            continue
        try:
            p_makedirs(os.path.dirname(src))
            os.replace(long_path(dst), long_path(src))
            moved_back += 1
        except OSError as exc:
            if drive_of(src) != drive_of(dst):
                try:
                    shutil.move(long_path(dst), long_path(src))
                    moved_back += 1
                except Exception as exc2:
                    errors.append(f"ошибка возврата {dst} -> {src}: {exc2}")
            else:
                errors.append(f"ошибка возврата {dst} -> {src}: {exc}")
    report.append(f"Файлов возвращено обратно: {moved_back} из {len(records)}")
    if errors:
        report.append("Ошибки отката:")
        report.extend("  " + e for e in errors[:100])

    # 3. Удалить созданные sidecar-файлы (только новые, не существовавшие до миграции)
    removed_sidecars = 0
    for group in ("series", "chapters"):
        for sc in plan.get("sidecars", {}).get(group, []):
            if sc.get("status") != "new":
                continue
            path = sc["path"]
            if not p_exists(path):
                continue
            try:
                obj = read_json(path)
                if isinstance(obj, dict) and obj.get("uid") == sc.get("uid"):
                    os.remove(long_path(path))
                    removed_sidecars += 1
            except Exception:
                pass
    report.append(f"Удалено созданных sidecar: {removed_sidecars}")

    # 4. Удаляем пустые новые каталоги (главы/серии/этапы), не трогая корень библиотеки
    removed_dirs = 0
    candidate_dirs: set[str] = set()
    series_root = root / "series"
    if p_isdir(series_root):
        for rel_dir in scan_dirs(series_root):
            candidate_dirs.add(os.path.join(str(series_root), rel_dir))
        candidate_dirs.add(str(series_root))
    for ce in plan.get("chapters", []):
        if ce.get("new_chapter_dir"):
            candidate_dirs.add(ce["new_chapter_dir"])
    for te in plan.get("titles", []):
        if te.get("new_folder"):
            candidate_dirs.add(te["new_folder"])
    for d in sorted(candidate_dirs, key=lambda x: len(Path(x).parts), reverse=True):
        if not is_within(d, root) or norm_key(d) == norm_key(root):
            continue
        try:
            if p_rmdir_if_empty(d):
                removed_dirs += 1
        except OSError:
            pass
    # .tmp если пуст
    tmp_dir = root / ".tmp"
    if p_isdir(tmp_dir):
        p_rmdir_if_empty(tmp_dir)
    report.append(f"Удалено пустых новых каталогов: {removed_dirs}")

    text = "\n".join(report) + "\n"
    (backup_dir / "rollback_report.txt").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 0 if not errors else 4


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Аудит, планирование и миграция библиотеки Manga Translator + Manga Tracker"
    )
    parser.add_argument("--library-root", help=r"Корень библиотеки, например D:\Manga (обязателен, кроме --rollback)")
    parser.add_argument("--tracker-db", default=str(DEFAULT_TRACKER_DB), help="Путь к tracker.db")
    parser.add_argument("--translator-db", default=str(DEFAULT_TRANSLATOR_DB), help="Путь к manga_db.sqlite")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", dest="apply", action="store_false", help="Только аудит и план (по умолчанию)")
    mode.add_argument("--apply", dest="apply", action="store_true", help="Применить миграцию")
    parser.set_defaults(apply=False)
    parser.add_argument("--map-overrides", help="JSON с ручными соответствиями глав/тайтлов/raw")
    parser.add_argument("--backup-dir", help="Папка для plan.json/audit.json/report.txt и бэкапов")
    parser.add_argument("--hash", action="store_true", help="Считать SHA-256 для контрольного инвентаря")
    parser.add_argument("--skip-tracker", action="store_true", help="Мигрировать только переводчик и файлы")
    parser.add_argument("--rollback", metavar="BACKUP_DIR", help="Откат по папке бэкапа (содержит plan.json)")
    args = parser.parse_args(argv)

    try:
        if args.rollback:
            return run_rollback(Path(args.rollback).resolve(), args.library_root)

        if not args.library_root:
            parser.error("--library-root обязателен")
        library_root = Path(os.path.abspath(str(args.library_root)))
        tracker_db = Path(args.tracker_db).resolve()
        translator_db = Path(args.translator_db).resolve()
        if not translator_db.exists():
            raise MigrationError(f"БД переводчика не найдена: {translator_db}")
        if not tracker_db.exists():
            raise MigrationError(f"БД трекера не найдена: {tracker_db}")

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_dir = (
            Path(args.backup_dir).resolve()
            if args.backup_dir
            else (DEFAULT_BACKUP_BASE / f"pre_library_{timestamp}").resolve()
        )
        args.tracker_db = str(tracker_db)
        args.translator_db = str(translator_db)

        plan, audit = build_plan(args, backup_dir)
        p_makedirs(backup_dir)
        write_json(backup_dir / "plan.json", plan)
        write_json(backup_dir / "audit.json", audit)
        write_json(backup_dir / "overrides.template.json", build_overrides_template(plan))
        report_before = render_report(plan, audit)
        (backup_dir / "report.txt").write_text(report_before, encoding="utf-8", newline="\n")

        print(report_before)
        print(f"\nОтчёт сохранён: {backup_dir / 'report.txt'}")
        if not args.apply:
            return 0

        return run_apply(plan, backup_dir, report_before)
    except MigrationError as exc:
        print(f"ОШИБКА: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
