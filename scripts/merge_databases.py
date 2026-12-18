#!/usr/bin/env python3
"""Объединение БД трекера и переводчика в единую `data/scanlate.db` (этап 3).

По умолчанию запускается dry-run: показывает план соответствия legacy-ID
переводчика каноническим `series`/`chapters`, конфликты, счётчики записей и
нарушения путей. Ничего не изменяет.

`--apply`:
  1. Делает бэкап обеих исходных БД через SQLite backup API в
     `data/backups/pre_unified_db_<timestamp>/`.
  2. Создаёт `data/scanlate.db.building` со схемой Alembic head.
  3. В одной транзакции переносит данные, сохраняя старые ID переводчика
     (`translator_titles.id`, `translator_chapters.id`, `pages.id` и т.д.).
  4. Проверяет integrity_check, foreign_key_check, количества записей, связи
     и пути внутри библиотеки.
  5. Атомарно заменяет `data/scanlate.db`; исходные БД не удаляются.

`--rollback <backup_dir>` возвращает исходные БД из бэкапа и убирает
`scanlate.db` (предварительно сохранив его копию в папку бэкапа).

Запускать только при остановленных приложениях.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

DEFAULT_TRACKER_DB = PROJECT_ROOT / "data" / "tracker.db"
DEFAULT_TRANSLATOR_DB = PROJECT_ROOT / "data" / "translator" / "manga_db.sqlite"
DEFAULT_TARGET_DB = PROJECT_ROOT / "data" / "scanlate.db"
DEFAULT_BACKUP_BASE = PROJECT_ROOT / "data" / "backups"

TRACKER_TABLES = ("series", "chapters", "check_runs", "jobs", "settings", "series_links", "chapter_links", "stage_states")
TRANSLATOR_SAME_TABLES = ("pages", "text_blocks", "glossary", "global_settings")


class MergeError(RuntimeError):
    """Ошибка объединения/проверки БД."""


# --------------------------------------------------------------------------- #
# Вспомогательные утилиты
# --------------------------------------------------------------------------- #

def _norm_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_within(path: str | Path, root: str | Path) -> bool:
    p = _norm_key(Path(path))
    r = _norm_key(Path(root))
    if p == r:
        return True
    return p.startswith(r.rstrip("\\/") + os.sep) or p.startswith(r.rstrip("\\/") + "/")


def _connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(str(path), timeout=15.0)
    con.row_factory = sqlite3.Row
    return con


def _table_columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [str(row[1]) for row in con.execute(f'PRAGMA table_info("{table}")').fetchall()]


def _table_exists(con: sqlite3.Connection, table: str) -> bool:
    return con.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone() is not None


def _count(con: sqlite3.Connection, table: str) -> int:
    if not _table_exists(con, table):
        return 0
    return int(con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])


def _sqlite_sequence(con: sqlite3.Connection) -> dict[str, int]:
    if not _table_exists(con, "sqlite_sequence"):
        return {}
    return {str(r[0]): int(r[1] or 0) for r in con.execute("SELECT name, seq FROM sqlite_sequence").fetchall()}


def _default_library_root() -> Path:
    env = os.environ.get("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        return Path(env.strip()).expanduser().resolve()
    return (PROJECT_ROOT / "library").resolve()


def _require_file(path: Path, label: str) -> None:
    if not path.is_file():
        raise MergeError(f"{label} не найдена: {path}")


# --------------------------------------------------------------------------- #
# Анализ исходных БД и план соответствия ID
# --------------------------------------------------------------------------- #

def _collect_path_violations(
    con: sqlite3.Connection,
    root: Path,
    *,
    unified: bool,
) -> list[dict[str, Any]]:
    """Проверяет, что все пути БД лежат внутри корня библиотеки."""
    violations: list[dict[str, Any]] = []
    root_str = str(root)

    def check(table: str, ident: Any, field: str, value: Any) -> None:
        if value is None or str(value).strip() == "":
            return
        if not _is_within(str(value), root):
            violations.append(
                {
                    "table": table,
                    "id": ident,
                    "field": field,
                    "path": str(value),
                    "reason": f"Путь вне библиотеки {root_str}",
                }
            )

    if "raw_path" in _table_columns(con, "chapters"):
        for row in con.execute("SELECT id, raw_path FROM chapters WHERE raw_path IS NOT NULL").fetchall():
            check("chapters", row["id"], "raw_path", row["raw_path"])
    if unified:
        title_table = "translator_titles"
        chapter_table = "translator_chapters"
    else:
        title_table = "titles"
        chapter_table = "chapters"

    for table, field in (
        (title_table, "folder_path"),
        (chapter_table, "folder_path"),
        ("pages", "file_path"),
        ("pages", "clean_path"),
    ):
        if not _table_exists(con, table) or field not in _table_columns(con, table):
            continue
        for row in con.execute(
            f'SELECT id, "{field}" AS path FROM "{table}" WHERE "{field}" IS NOT NULL'
        ).fetchall():
            check(table, row["id"], field, row["path"])
    return violations


def analyze_sources(
    tracker_db: Path,
    translator_db: Path,
    library_root: Path,
) -> tuple[dict[str, Any], dict[int, int], dict[int, int]]:
    """Строит план объединения. Возвращает (отчёт, title_map, chapter_map)."""
    _require_file(tracker_db, "БД трекера")
    _require_file(translator_db, "БД переводчика")

    tracker = _connect(tracker_db)
    translator = _connect(translator_db)
    try:
        # Обязательные таблицы и колонки.
        required_tracker = ("series", "chapters", "series_links", "chapter_links")
        required_translator = ("titles", "chapters", "pages", "text_blocks", "glossary", "global_settings")
        for table in required_tracker:
            if not _table_exists(tracker, table):
                raise MergeError(f"В БД трекера нет таблицы {table}: {tracker_db}")
        for table in required_translator:
            if not _table_exists(translator, table):
                raise MergeError(f"В БД переводчика нет таблицы {table}: {translator_db}")

        for table in ("series", "chapters"):
            if "uid" not in _table_columns(tracker, table):
                raise MergeError(f"В таблице трекера {table} нет колонки uid — сначала выполните миграции Alembic")
        if "uid" not in _table_columns(translator, "titles") or "uid" not in _table_columns(translator, "chapters"):
            raise MergeError("В БД переводчика нет колонок uid — библиотечная миграция не завершена")

        conflicts: list[str] = []
        warnings: list[str] = []

        series_rows = {
            int(r["id"]): dict(r) for r in tracker.execute("SELECT * FROM series").fetchall()
        }
        tracker_chapters = {
            int(r["id"]): dict(r) for r in tracker.execute("SELECT * FROM chapters").fetchall()
        }
        title_rows = {
            int(r["id"]): dict(r) for r in translator.execute("SELECT * FROM titles").fetchall()
        }
        translator_chapters = {
            int(r["id"]): dict(r) for r in translator.execute("SELECT * FROM chapters").fetchall()
        }

        # --- Серии/тайтлы ---
        title_map: dict[int, int] = {}
        series_links = [dict(r) for r in tracker.execute("SELECT * FROM series_links ORDER BY translator_title_id").fetchall()]
        seen_series: set[int] = set()
        for link in series_links:
            tid = int(link["translator_title_id"])
            sid = int(link["tracker_series_id"])
            if sid not in series_rows:
                conflicts.append(f"series_links ведёт на несуществующую каноническую серию {sid} (translator_title_id={tid})")
                continue
            if tid not in title_rows:
                conflicts.append(f"series_links ведёт на несуществующий тайтл переводчика {tid} (tracker_series_id={sid})")
                continue
            if tid in title_map:
                conflicts.append(f"translator_title_id={tid} имеет несколько связей series_links")
                continue
            t_uid = title_rows[tid].get("uid")
            s_uid = series_rows[sid].get("uid")
            if t_uid and s_uid and str(t_uid) != str(s_uid):
                conflicts.append(f"UID тайтла переводчика {tid} ({t_uid}) не совпадает с UID серии {sid} ({s_uid})")
                continue
            if link.get("series_uid") and s_uid and str(link["series_uid"]) != str(s_uid):
                conflicts.append(f"series_links.series_uid не совпадает с series.uid для series_id={sid}")
                continue
            title_map[tid] = sid
            seen_series.add(sid)
        for tid in title_rows:
            if tid not in title_map:
                conflicts.append(f"Тайтл переводчика {tid} ({title_rows[tid].get('name')}) не привязан через series_links")
        for sid in series_rows:
            if sid not in seen_series:
                warnings.append(f"Каноническая серия {sid} не имеет соответствующего тайтла переводчика (это допустимо)")

        # --- Главы ---
        chapter_map: dict[int, int] = {}
        chapter_links = [dict(r) for r in tracker.execute("SELECT * FROM chapter_links ORDER BY translator_chapter_id").fetchall()]
        for link in chapter_links:
            tcid = int(link["translator_chapter_id"])
            ccid = int(link["tracker_chapter_id"])
            if ccid not in tracker_chapters:
                conflicts.append(f"chapter_links ведёт на несуществующую каноническую главу {ccid} (translator_chapter_id={tcid})")
                continue
            if tcid not in translator_chapters:
                conflicts.append(f"chapter_links ведёт на несуществующую главу переводчика {tcid} (tracker_chapter_id={ccid})")
                continue
            if tcid in chapter_map:
                conflicts.append(f"translator_chapter_id={tcid} имеет несколько связей chapter_links")
                continue
            tc = translator_chapters[tcid]
            cc = tracker_chapters[ccid]
            if tc.get("uid") and cc.get("uid") and str(tc["uid"]) != str(cc["uid"]):
                conflicts.append(f"UID главы переводчика {tcid} ({tc.get('uid')}) не совпадает с UID канонической главы {ccid} ({cc.get('uid')})")
                continue
            if link.get("chapter_uid") and cc.get("uid") and str(link["chapter_uid"]) != str(cc["uid"]):
                conflicts.append(f"chapter_links.chapter_uid не совпадает с chapters.uid для chapter_id={ccid}")
                continue
            tid = int(tc["title_id"])
            sid = title_map.get(tid)
            if sid is None:
                conflicts.append(f"Глава переводчика {tcid} ссылается на непривязанный тайтл {tid}")
                continue
            if int(cc["series_id"]) != sid:
                conflicts.append(
                    f"Глава переводчика {tcid} относится к серии {sid}, "
                    f"а каноническая глава {ccid} — к серии {cc.get('series_id')}"
                )
                continue
            chapter_map[tcid] = ccid
        for tcid in translator_chapters:
            if tcid not in chapter_map:
                conflicts.append(
                    f"Глава переводчика {tcid} (title_id={translator_chapters[tcid].get('title_id')}, "
                    f"номер {translator_chapters[tcid].get('chapter_number')}) не привязана через chapter_links"
                )

        # --- Сироты внутри БД переводчика ---
        orphan_pages = translator.execute(
            "SELECT COUNT(*) FROM pages WHERE chapter_id IS NULL OR chapter_id NOT IN (SELECT id FROM chapters)"
        ).fetchone()[0]
        orphan_blocks = translator.execute(
            "SELECT COUNT(*) FROM text_blocks WHERE page_id IS NULL OR page_id NOT IN (SELECT id FROM pages)"
        ).fetchone()[0]
        orphan_glossary = translator.execute(
            "SELECT COUNT(*) FROM glossary WHERE title_id NOT IN (SELECT id FROM titles)"
        ).fetchone()[0]
        if orphan_pages:
            conflicts.append(f"В pages найдено сирот без главы переводчика: {orphan_pages}")
        if orphan_blocks:
            conflicts.append(f"В text_blocks найдено сирот без страницы: {orphan_blocks}")
        if orphan_glossary:
            conflicts.append(f"В glossary найдено записей без тайтла: {orphan_glossary}")

        # --- Пути внутри библиотеки ---
        path_violations = _collect_path_violations(tracker, library_root, unified=False)
        path_violations += _collect_path_violations(translator, library_root, unified=False)

        # --- Счётчики ---
        counts = {
            "tracker": {t: _count(tracker, t) for t in TRACKER_TABLES},
            "translator": {
                "titles": _count(translator, "titles"),
                "chapters": _count(translator, "chapters"),
                **{t: _count(translator, t) for t in TRANSLATOR_SAME_TABLES},
            },
        }

        report: dict[str, Any] = {
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "tracker_db": str(tracker_db),
            "translator_db": str(translator_db),
            "library_root": str(library_root),
            "ok": not conflicts and not path_violations,
            "conflicts": conflicts,
            "warnings": warnings,
            "counts": counts,
            "mapping": {
                "titles_total": len(title_rows),
                "titles_mapped": len(title_map),
                "chapters_total": len(translator_chapters),
                "chapters_mapped": len(chapter_map),
                "series_links": [
                    {
                        "translator_title_id": int(l["translator_title_id"]),
                        "tracker_series_id": int(l["tracker_series_id"]),
                        "series_uid": l.get("series_uid"),
                    }
                    for l in series_links
                ],
                "chapter_links": [
                    {
                        "translator_chapter_id": int(l["translator_chapter_id"]),
                        "tracker_chapter_id": int(l["tracker_chapter_id"]),
                        "chapter_uid": l.get("chapter_uid"),
                    }
                    for l in chapter_links
                ],
            },
            "path_violations": {
                "total": len(path_violations),
                "items": path_violations[:50],
            },
            "sqlite_sequences": {
                "tracker": _sqlite_sequence(tracker),
                "translator": _sqlite_sequence(translator),
            },
        }
        return report, title_map, chapter_map
    finally:
        tracker.close()
        translator.close()


# --------------------------------------------------------------------------- #
# Бэкап и перенос
# --------------------------------------------------------------------------- #

def _backup_sqlite(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    src_con = sqlite3.connect(str(src))
    try:
        dst_con = sqlite3.connect(str(dst))
        try:
            src_con.backup(dst_con)
        finally:
            dst_con.close()
    finally:
        src_con.close()


def _copy_same_table(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    src_table: str,
    dst_table: str | None = None,
) -> int:
    dst_table = dst_table or src_table
    src_cols = _table_columns(src, src_table)
    dst_cols = set(_table_columns(dst, dst_table))
    # Лишние колонки источника игнорируем, отсутствующие в источнике колонки
    # цели получат server default.
    columns = [c for c in src_cols if c in dst_cols]
    if not columns:
        return 0
    placeholders = ", ".join("?" for _ in columns)
    col_sql = ", ".join(f'"{c}"' for c in columns)
    sql = f'INSERT INTO "{dst_table}" ({col_sql}) VALUES ({placeholders})'
    select_cols = ", ".join(f'"{c}"' for c in columns)
    rows = src.execute(f'SELECT {select_cols} FROM "{src_table}"').fetchall()
    data = [tuple(row[c] for c in columns) for row in rows]
    if data:
        dst.executemany(sql, data)
    return len(data)


def _copy_translator_title_rows(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    title_map: dict[int, int],
) -> int:
    src_cols = [c for c in _table_columns(src, "titles") if c != "uid"]
    dst_cols = set(_table_columns(dst, "translator_titles"))
    cols = [c for c in src_cols if c in dst_cols]
    insert_cols = cols + ["canonical_series_id"]
    placeholders = ", ".join("?" for _ in insert_cols)
    sql = f"INSERT INTO translator_titles ({', '.join(insert_cols)}) VALUES ({placeholders})"
    rows = src.execute(f"SELECT {', '.join(cols)} FROM titles").fetchall()
    data = [tuple(row[c] for c in cols) + (title_map[int(row['id'])],) for row in rows]
    if data:
        dst.executemany(sql, data)
    return len(data)


def _copy_translator_chapter_rows(
    src: sqlite3.Connection,
    dst: sqlite3.Connection,
    chapter_map: dict[int, int],
) -> int:
    src_cols = [c for c in _table_columns(src, "chapters") if c != "uid"]
    dst_cols = set(_table_columns(dst, "translator_chapters"))
    cols = [c for c in src_cols if c in dst_cols]
    insert_cols = cols + ["canonical_chapter_id"]
    placeholders = ", ".join("?" for _ in insert_cols)
    sql = f"INSERT INTO translator_chapters ({', '.join(insert_cols)}) VALUES ({placeholders})"
    rows = src.execute(f"SELECT {', '.join(cols)} FROM chapters").fetchall()
    data = [tuple(row[c] for c in cols) + (chapter_map[int(row['id'])],) for row in rows]
    if data:
        dst.executemany(sql, data)
    return len(data)


def _apply_sqlite_sequences(
    target: sqlite3.Connection,
    seqs: dict[str, int],
    renames: dict[str, str],
) -> None:
    if not seqs:
        return
    if not _table_exists(target, "sqlite_sequence"):
        return
    for src_name, seq in seqs.items():
        name = renames.get(src_name, src_name)
        row = target.execute("SELECT seq FROM sqlite_sequence WHERE name = ?", (name,)).fetchone()
        if row is None:
            target.execute("INSERT INTO sqlite_sequence(name, seq) VALUES (?, ?)", (name, int(seq)))
        elif int(row[0] or 0) < int(seq):
            target.execute("UPDATE sqlite_sequence SET seq = ? WHERE name = ?", (int(seq), name))


def _verify_target(
    target_path: Path,
    tracker_db: Path,
    translator_db: Path,
    library_root: Path,
    expected_counts: dict[str, Any],
    title_map: dict[int, int],
    chapter_map: dict[int, int],
) -> dict[str, Any]:
    con = _connect(target_path)
    try:
        integrity = [r[0] for r in con.execute("PRAGMA integrity_check").fetchall()]
        fk_errors = [dict(r) for r in con.execute("PRAGMA foreign_key_check").fetchall()]
        errors: list[str] = []
        if integrity != ["ok"]:
            errors.append(f"integrity_check: {integrity}")
        if fk_errors:
            errors.append(f"foreign_key_check: {len(fk_errors)} нарушений")
        if not fk_errors:
            # временно включаем FK-проверку на данных не нужно — PRAGMA уже всё проверил
            pass

        # Счётчики.
        expected = {
            **expected_counts["tracker"],
            "translator_titles": expected_counts["translator"]["titles"],
            "translator_chapters": expected_counts["translator"]["chapters"],
            **{t: expected_counts["translator"][t] for t in TRANSLATOR_SAME_TABLES},
        }
        actual_counts = {t: _count(con, t) for t in expected}
        for table, exp in expected.items():
            if actual_counts.get(table) != exp:
                errors.append(f"Количество записей {table}: ожидалось {exp}, получено {actual_counts.get(table)}")

        # Связи и целостность legacy-ссылок.
        checks = {
            "translator_titles без канонической серии": (
                "SELECT COUNT(*) FROM translator_titles t LEFT JOIN series s ON s.id = t.canonical_series_id WHERE s.id IS NULL"
            ),
            "translator_chapters без канонической главы": (
                "SELECT COUNT(*) FROM translator_chapters c LEFT JOIN chapters ch ON ch.id = c.canonical_chapter_id WHERE ch.id IS NULL"
            ),
            "translator_chapters без тайтла переводчика": (
                "SELECT COUNT(*) FROM translator_chapters c LEFT JOIN translator_titles t ON t.id = c.title_id WHERE t.id IS NULL"
            ),
            "глава переводчика не совпадает с серией тайтла": (
                "SELECT COUNT(*) FROM translator_chapters c "
                "JOIN translator_titles t ON t.id = c.title_id "
                "JOIN chapters ch ON ch.id = c.canonical_chapter_id "
                "WHERE ch.series_id != t.canonical_series_id"
            ),
            "pages без главы переводчика": (
                "SELECT COUNT(*) FROM pages p LEFT JOIN translator_chapters c ON c.id = p.chapter_id WHERE c.id IS NULL"
            ),
            "text_blocks без страницы": (
                "SELECT COUNT(*) FROM text_blocks b LEFT JOIN pages p ON p.id = b.page_id WHERE p.id IS NULL"
            ),
            "glossary без тайтла переводчика": (
                "SELECT COUNT(*) FROM glossary g LEFT JOIN translator_titles t ON t.id = g.title_id WHERE t.id IS NULL"
            ),
            "series_links без канонической серии": (
                "SELECT COUNT(*) FROM series_links l LEFT JOIN series s ON s.id = l.tracker_series_id WHERE s.id IS NULL"
            ),
            "series_links без тайтла переводчика": (
                "SELECT COUNT(*) FROM series_links l LEFT JOIN translator_titles t ON t.id = l.translator_title_id WHERE t.id IS NULL"
            ),
            "chapter_links без канонической главы": (
                "SELECT COUNT(*) FROM chapter_links l LEFT JOIN chapters ch ON ch.id = l.tracker_chapter_id WHERE ch.id IS NULL"
            ),
            "chapter_links без главы переводчика": (
                "SELECT COUNT(*) FROM chapter_links l LEFT JOIN translator_chapters c ON c.id = l.translator_chapter_id WHERE c.id IS NULL"
            ),
        }
        link_checks = {}
        for label, sql in checks.items():
            n = int(con.execute(sql).fetchone()[0])
            link_checks[label] = n
            if n:
                errors.append(f"{label}: {n}")

        # Проверка соответствия mapping (страховка от путаницы ID).
        for tid, sid in title_map.items():
            row = con.execute(
                "SELECT canonical_series_id FROM translator_titles WHERE id = ?", (tid,)
            ).fetchone()
            if row is None or int(row[0]) != int(sid):
                errors.append(f"Нарушен mapping тайтла {tid} -> серия {sid}")
                break
        for tcid, ccid in chapter_map.items():
            row = con.execute(
                "SELECT canonical_chapter_id FROM translator_chapters WHERE id = ?", (tcid,)
            ).fetchone()
            if row is None or int(row[0]) != int(ccid):
                errors.append(f"Нарушен mapping главы {tcid} -> каноническая глава {ccid}")
                break

        # UID-соответствия legacy ↔ canonical.
        uid_mismatch_titles = int(con.execute(
            """
            SELECT COUNT(*) FROM translator_titles t
            JOIN series s ON s.id = t.canonical_series_id
            JOIN series_links l ON l.translator_title_id = t.id
            WHERE l.series_uid != s.uid
            """
        ).fetchone()[0])
        uid_mismatch_chapters = int(con.execute(
            """
            SELECT COUNT(*) FROM translator_chapters c
            JOIN chapters ch ON ch.id = c.canonical_chapter_id
            JOIN chapter_links l ON l.translator_chapter_id = c.id
            WHERE l.chapter_uid != ch.uid
            """
        ).fetchone()[0])
        if uid_mismatch_titles:
            errors.append(f"Несовпадение UID в series_links: {uid_mismatch_titles}")
        if uid_mismatch_chapters:
            errors.append(f"Несовпадение UID в chapter_links: {uid_mismatch_chapters}")

        # Пути внутри корня библиотеки.
        path_violations = _collect_path_violations(con, library_root, unified=True)
        if path_violations:
            errors.append(f"Найдено путей вне библиотеки: {len(path_violations)}")

        alembic_version = None
        if _table_exists(con, "alembic_version"):
            row = con.execute("SELECT version_num FROM alembic_version").fetchone()
            alembic_version = row[0] if row else None
        expected_alembic_head = _expected_alembic_head() or "0007"
        if alembic_version != expected_alembic_head:
            errors.append(f"Неожиданная версия Alembic в целевой БД: {alembic_version}")

        return {
            "ok": not errors,
            "errors": errors,
            "integrity_check": integrity,
            "foreign_key_check_errors": len(fk_errors),
            "counts": actual_counts,
            "link_checks": link_checks,
            "uid_mismatch_titles": uid_mismatch_titles,
            "uid_mismatch_chapters": uid_mismatch_chapters,
            "path_violations": len(path_violations),
            "alembic_version": alembic_version,
        }
    finally:
        con.close()


def _expected_alembic_head() -> str | None:
    """Возвращает head-ревизию Alembic из каталога проекта."""
    try:
        from alembic.config import Config as AlembicConfig
        from alembic.script import ScriptDirectory

        config = AlembicConfig(str(PROJECT_ROOT / "alembic.ini"))
        config.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
        return ScriptDirectory.from_config(config).get_current_head()
    except Exception:
        return None


def _unique_backup_dir(base: Path, timestamp: str) -> Path:
    candidate = base / f"pre_unified_db_{timestamp}"
    counter = 2
    while candidate.exists():
        candidate = base / f"pre_unified_db_{timestamp}_{counter}"
        counter += 1
    return candidate


def merge_databases(
    tracker_db: str | Path = DEFAULT_TRACKER_DB,
    translator_db: str | Path = DEFAULT_TRANSLATOR_DB,
    target_db: str | Path = DEFAULT_TARGET_DB,
    backup_base: str | Path = DEFAULT_BACKUP_BASE,
    library_root: str | Path | None = None,
    *,
    apply: bool = False,
    timestamp: str | None = None,
) -> dict[str, Any]:
    """Dry-run или применение объединения БД. Возвращает отчёт."""
    tracker_path = Path(tracker_db).expanduser().resolve()
    translator_path = Path(translator_db).expanduser().resolve()
    target_path = Path(target_db).expanduser().resolve()
    backup_root = Path(backup_base).expanduser().resolve()
    root = Path(library_root).expanduser().resolve() if library_root else _default_library_root()
    stamp = timestamp or datetime.now().strftime("%Y%m%d_%H%M%S")

    plan, title_map, chapter_map = analyze_sources(tracker_path, translator_path, root)
    report: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "target_db": str(target_path),
        **plan,
    }
    if not plan["ok"]:
        report["applied"] = False
        report["status"] = "conflicts"
        return report

    if not apply:
        report["applied"] = False
        report["status"] = "dry_run_ok"
        return report

    if target_path.exists():
        report["target_existed"] = True
    backup_dir = _unique_backup_dir(backup_root, stamp)
    backup_dir.mkdir(parents=True, exist_ok=False)
    report["backup_dir"] = str(backup_dir)

    # 1. Бэкапы исходников через SQLite backup API.
    _backup_sqlite(tracker_path, backup_dir / "tracker.db")
    _backup_sqlite(translator_path, backup_dir / "manga_db.sqlite")
    if target_path.exists():
        _backup_sqlite(target_path, backup_dir / "scanlate.db.existing")
    (backup_dir / "plan.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    target_path.parent.mkdir(parents=True, exist_ok=True)
    building = target_path.with_name(target_path.name + ".building")
    if building.exists():
        building.unlink()
    for suffix in ("-wal", "-shm"):
        side = Path(str(building) + suffix)
        if side.exists():
            side.unlink()

    try:
        # 2. Схема unified DB из Alembic head.
        from scanlate.tracker.migrations import run_migrations

        run_migrations("sqlite:///" + building.as_posix())

        # 3. Перенос данных одной транзакцией.
        src_tracker = _connect(tracker_path)
        src_translator = _connect(translator_path)
        dst = sqlite3.connect(str(building))
        dst.row_factory = sqlite3.Row
        try:
            src_tracker.execute("PRAGMA busy_timeout = 15000")
            src_translator.execute("PRAGMA busy_timeout = 15000")
            dst.execute("PRAGMA foreign_keys = ON")
            dst.execute("PRAGMA journal_mode = WAL")
            dst.execute("BEGIN IMMEDIATE")

            for table in TRACKER_TABLES:
                _copy_same_table(src_tracker, dst, table)
            _copy_translator_title_rows(src_translator, dst, title_map)
            _copy_translator_chapter_rows(src_translator, dst, chapter_map)
            for table in TRANSLATOR_SAME_TABLES:
                _copy_same_table(src_translator, dst, table)

            # Сохраняем sqlite_sequence (включая «дыры» после удалённых записей).
            _apply_sqlite_sequences(
                dst,
                _sqlite_sequence(src_tracker),
                {},
            )
            _apply_sqlite_sequences(
                dst,
                _sqlite_sequence(src_translator),
                {"titles": "translator_titles", "chapters": "translator_chapters"},
            )
            dst.execute("COMMIT")
        except Exception:
            dst.execute("ROLLBACK")
            raise
        finally:
            src_tracker.close()
            src_translator.close()
            dst.close()

        # 4. Проверки временной БД до подмены.
        verification = _verify_target(
            building,
            tracker_path,
            translator_path,
            root,
            plan["counts"],
            title_map,
            chapter_map,
        )
        report["verification"] = verification
        if not verification["ok"]:
            raise MergeError("Проверка объединённой БД не пройдена: " + "; ".join(verification["errors"]))

        # 5. Атомарная подмена целевого файла.
        for suffix in ("-wal", "-shm"):
            side = Path(str(target_path) + suffix)
            if side.exists():
                side.unlink()
        os.replace(building, target_path)

        report["applied"] = True
        report["status"] = "applied"
        report["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        (backup_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return report
    except Exception as exc:
        report["applied"] = False
        report["status"] = "failed"
        report["error"] = str(exc)
        try:
            if building.exists():
                building.unlink()
        except OSError:
            pass
        try:
            (backup_dir / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            pass
        if isinstance(exc, MergeError):
            raise
        raise MergeError(str(exc)) from exc


# --------------------------------------------------------------------------- #
# Откат
# --------------------------------------------------------------------------- #

def rollback(
    backup_dir: str | Path,
    tracker_db: str | Path = DEFAULT_TRACKER_DB,
    translator_db: str | Path = DEFAULT_TRANSLATOR_DB,
    target_db: str | Path = DEFAULT_TARGET_DB,
) -> dict[str, Any]:
    """Откатывает объединение: восстанавливает исходные БД из бэкапа.

    Текущий `scanlate.db` (если есть) сохраняется в `backup_dir/scanlate.db.rolledback`,
    затем удаляется, чтобы приложение не продолжило работать с объединённой БД.
    """
    bdir = Path(backup_dir).expanduser().resolve()
    tracker_path = Path(tracker_db).expanduser().resolve()
    translator_path = Path(translator_db).expanduser().resolve()
    target_path = Path(target_db).expanduser().resolve()
    for name in ("tracker.db", "manga_db.sqlite"):
        if not (bdir / name).is_file():
            raise MergeError(f"В папке бэкапа нет файла {name}: {bdir}")

    moved_target = None
    if target_path.exists():
        moved = bdir / "scanlate.db.rolledback"
        _backup_sqlite(target_path, moved)
        moved_target = str(moved)

    tracker_path.parent.mkdir(parents=True, exist_ok=True)
    translator_path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(bdir / "tracker.db", tracker_path)
    shutil.copy2(bdir / "manga_db.sqlite", translator_path)
    for base in (tracker_path, translator_path):
        for suffix in ("-wal", "-shm"):
            side = Path(str(base) + suffix)
            if side.exists():
                side.unlink()

    if target_path.exists():
        target_path.unlink()
    for suffix in ("-wal", "-shm"):
        side = Path(str(target_path) + suffix)
        if side.exists():
            side.unlink()

    return {
        "ok": True,
        "backup_dir": str(bdir),
        "restored_tracker_db": str(tracker_path),
        "restored_translator_db": str(translator_path),
        "removed_target_db": str(target_path),
        "previous_target_backup": moved_target,
    }


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def _print_report(report: dict[str, Any]) -> None:
    print("=" * 72)
    print(f"Объединение БД: режим {report.get('mode')}, статус {report.get('status')}")
    print(f"  tracker:    {report.get('tracker_db')}")
    print(f"  translator: {report.get('translator_db')}")
    print(f"  target:     {report.get('target_db')}")
    print(f"  library:    {report.get('library_root')}")
    if "backup_dir" in report:
        print(f"  backup:     {report['backup_dir']}")
    counts = report.get("counts", {})
    print("  Записи трекера: " + ", ".join(f"{k}={v}" for k, v in counts.get("tracker", {}).items()))
    print("  Записи переводчика: " + ", ".join(f"{k}={v}" for k, v in counts.get("translator", {}).items()))
    mapping = report.get("mapping", {})
    print(
        f"  Соответствие ID: тайтлы {mapping.get('titles_mapped')}/{mapping.get('titles_total')}, "
        f"главы {mapping.get('chapters_mapped')}/{mapping.get('chapters_total')}"
    )
    pv = report.get("path_violations", {})
    print(f"  Пути вне библиотеки: {pv.get('total', 0)}")
    warnings = report.get("warnings") or []
    if warnings:
        print(f"  Предупреждения ({len(warnings)}):")
        for item in warnings[:20]:
            print(f"    - {item}")
    conflicts = report.get("conflicts") or []
    if conflicts:
        print(f"  КОНФЛИКТЫ ({len(conflicts)}):")
        for item in conflicts[:50]:
            print(f"    - {item}")
    verification = report.get("verification")
    if verification:
        print(
            "  Проверка: integrity=" + str(verification.get("integrity_check")),
            f"fk_errors={verification.get('foreign_key_check_errors')}",
            f"alembic={verification.get('alembic_version')}",
        )
        if verification.get("errors"):
            for err in verification["errors"]:
                print(f"    ! {err}")
    if report.get("error"):
        print(f"  ОШИБКА: {report['error']}")
    print("=" * 72)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Объединение БД трекера и переводчика в data/scanlate.db")
    parser.add_argument("--tracker-db", default=str(DEFAULT_TRACKER_DB))
    parser.add_argument("--translator-db", default=str(DEFAULT_TRANSLATOR_DB))
    parser.add_argument("--target-db", default=str(DEFAULT_TARGET_DB))
    parser.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_BASE))
    parser.add_argument("--library-root", default=None)
    parser.add_argument("--apply", action="store_true", help="выполнить объединение (по умолчанию dry-run)")
    parser.add_argument("--json", action="store_true", help="вывести отчёт в JSON")
    parser.add_argument("--rollback", metavar="BACKUP_DIR", help="откатить объединение из папки бэкапа")
    args = parser.parse_args(argv)

    try:
        if args.rollback:
            result = {
                "mode": "rollback",
                **rollback(
                    args.rollback,
                    tracker_db=args.tracker_db,
                    translator_db=args.translator_db,
                    target_db=args.target_db,
                ),
            }
            if args.json:
                print(json.dumps(result, ensure_ascii=False, indent=2))
            else:
                _print_report(result)
            return 0

        report = merge_databases(
            tracker_db=args.tracker_db,
            translator_db=args.translator_db,
            target_db=args.target_db,
            backup_base=args.backup_dir,
            library_root=args.library_root,
            apply=args.apply,
        )
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            _print_report(report)
        return 0 if report.get("ok") and report.get("status") in ("dry_run_ok", "applied") else 1
    except MergeError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
