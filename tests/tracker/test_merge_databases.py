"""Тесты офлайн-объединения БД (этап 3): dry-run, apply, проверки и откат."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "merge_databases", PROJECT_ROOT / "scripts" / "merge_databases.py"
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


merge = _load_script()


def _make_tracker_db(path: Path) -> None:
    from scanlate.tracker.migrations import run_migrations

    run_migrations("sqlite:///" + path.as_posix())
    con = sqlite3.connect(path)
    con.execute(
        """
        INSERT INTO series (
            id, uid, title_original, title_ru, platform, source_url, description,
            status, is_tracked, created_at, updated_at
        ) VALUES (10, 'series-uid-1', 'S', 'S', 'other', 'https://example.com/s', '',
                  'ongoing', 0, '2026-01-01 00:00:00', '2026-01-01 00:00:00')
        """
    )
    con.execute(
        """
        INSERT INTO chapters (
            id, uid, series_id, number, label, kind, released, first_seen_at,
            downloaded, translated, published, access_status, raw_status,
            created_at, updated_at
        ) VALUES (100, 'chapter-uid-1', 10, 1.0, '1', 'regular', 1,
                  '2026-01-01 00:00:00', 0, 0, 0, 'unknown', 'none',
                  '2026-01-01 00:00:00', '2026-01-01 00:00:00')
        """
    )
    con.execute(
        "INSERT INTO series_links (series_uid, tracker_series_id, translator_title_id) "
        "VALUES ('series-uid-1', 10, 3)"
    )
    con.execute(
        "INSERT INTO chapter_links (chapter_uid, series_uid, tracker_chapter_id, translator_chapter_id) "
        "VALUES ('chapter-uid-1', 'series-uid-1', 100, 7)"
    )
    con.commit()
    con.close()


def _make_old_translator_db(path: Path, library_root: Path, *, unlinked: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    series_dir = library_root / "series" / "S"
    chapter_dir = series_dir / "chapters" / "Глава 001" / "translation"
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE titles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            folder_path TEXT NOT NULL,
            description TEXT DEFAULT '',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            default_font_size INTEGER DEFAULT 14,
            detector_model TEXT DEFAULT 'yolo_manga.pt',
            clean_model TEXT DEFAULT 'anime-manga-big-lama.pt',
            detect_conf REAL DEFAULT 0.25,
            auto_oval_bubble INTEGER DEFAULT 1,
            default_padding TEXT DEFAULT 'safe',
            default_hyphenation INTEGER DEFAULT 1,
            font_bubble TEXT DEFAULT 'v_CCFaceFront',
            font_thought TEXT DEFAULT 'v_CCFaceFront',
            font_sfx TEXT DEFAULT 'v_Mighty Zeo 2.0',
            uid TEXT
        );
        CREATE TABLE chapters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_id INTEGER,
            volume_number TEXT DEFAULT '1',
            chapter_number TEXT NOT NULL,
            folder_path TEXT,
            work_seconds INTEGER DEFAULT 0,
            timer_started_at INTEGER,
            timer_last_seen_at INTEGER,
            cached_replicas_count INTEGER,
            cached_words_count INTEGER,
            uid TEXT
        );
        CREATE TABLE pages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chapter_id INTEGER,
            page_number INTEGER,
            file_path TEXT NOT NULL,
            clean_path TEXT,
            panels_json TEXT DEFAULT '[]',
            status TEXT DEFAULT 'raw'
        );
        CREATE TABLE text_blocks (
            id TEXT PRIMARY KEY,
            page_id INTEGER,
            x REAL, y REAL, width REAL, height REAL,
            rotation REAL DEFAULT 0.0,
            jap_text TEXT DEFAULT '', rus_text TEXT DEFAULT '', speaker TEXT DEFAULT '',
            order_index INTEGER DEFAULT 0,
            font_size INTEGER, font_family TEXT DEFAULT 'v_CCFaceFront',
            is_bold INTEGER DEFAULT 0, is_italic INTEGER DEFAULT 0,
            is_uppercase INTEGER DEFAULT 0, has_stroke INTEGER DEFAULT 0,
            shape TEXT DEFAULT 'rect', padding_mode TEXT DEFAULT 'safe',
            min_hyphens INTEGER DEFAULT 1, status TEXT DEFAULT 'new',
            text_color TEXT DEFAULT 'black', class_id INTEGER DEFAULT 0
        );
        CREATE TABLE glossary (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title_id INTEGER NOT NULL,
            jap_word TEXT NOT NULL,
            rus_word TEXT NOT NULL,
            context TEXT DEFAULT ''
        );
        CREATE TABLE global_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            default_font_size INTEGER DEFAULT 14,
            detector_model TEXT DEFAULT 'yolo_manga.pt',
            clean_model TEXT DEFAULT 'anime-manga-big-lama.pt',
            detect_conf REAL DEFAULT 0.25,
            auto_oval_bubble INTEGER DEFAULT 1,
            default_padding TEXT DEFAULT 'safe',
            default_hyphenation INTEGER DEFAULT 1,
            font_bubble TEXT DEFAULT 'v_CCFaceFront',
            font_thought TEXT DEFAULT 'v_CCFaceFront',
            font_sfx TEXT DEFAULT 'v_Mighty Zeo 2.0'
        );
        """
    )
    title_uid = "other-uid" if unlinked else "series-uid-1"
    con.execute(
        "INSERT INTO titles (id, name, folder_path, description, uid) VALUES (3, 'S', ?, 'desc', ?)",
        (str(series_dir), title_uid),
    )
    con.execute(
        "INSERT INTO chapters (id, title_id, volume_number, chapter_number, folder_path, work_seconds, uid) "
        "VALUES (7, 3, '1', '1', ?, 42, 'chapter-uid-1')",
        (str(chapter_dir),),
    )
    con.execute(
        "INSERT INTO pages (id, chapter_id, page_number, file_path, clean_path, status) "
        "VALUES (11, 7, 1, ?, ?, 'done')",
        (str(chapter_dir / "1.png"), str(chapter_dir / "clean" / "1.png")),
    )
    con.execute(
        "INSERT INTO text_blocks (id, page_id, x, y, width, height, jap_text, rus_text, status) "
        "VALUES ('block-1', 11, 0.1, 0.2, 0.3, 0.4, '日本', 'Россия', 'translated')"
    )
    con.execute(
        "INSERT INTO glossary (id, title_id, jap_word, rus_word, context) VALUES (5, 3, '日本', 'Россия', 'ctx')"
    )
    con.execute("INSERT INTO global_settings (id, default_font_size, font_bubble) VALUES (1, 16, 'Font')")
    con.execute("UPDATE sqlite_sequence SET seq = 50 WHERE name = 'chapters'")
    con.commit()
    con.close()


def _sources(tmp_path):
    lib = tmp_path / "library"
    tracker = tmp_path / "tracker.db"
    translator = tmp_path / "translator" / "manga_db.sqlite"
    _make_tracker_db(tracker)
    _make_old_translator_db(translator, lib)
    return tracker, translator, lib


def test_dry_run_reports_mapping_and_writes_nothing(tmp_path):
    tracker, translator, lib = _sources(tmp_path)
    target = tmp_path / "scanlate.db"
    backup = tmp_path / "backups"

    report = merge.merge_databases(
        tracker, translator, target, backup, lib, apply=False
    )

    assert report["ok"] is True
    assert report["status"] == "dry_run_ok"
    assert report["applied"] is False
    assert report["mapping"]["titles_mapped"] == 1
    assert report["mapping"]["chapters_mapped"] == 1
    assert report["path_violations"]["total"] == 0
    assert not target.exists()
    assert not backup.exists()


def test_apply_merges_data_preserves_ids_and_backups(tmp_path):
    tracker, translator, lib = _sources(tmp_path)
    target = tmp_path / "scanlate.db"
    backup = tmp_path / "backups"

    report = merge.merge_databases(
        tracker, translator, target, backup, lib, apply=True, timestamp="20261216_120000"
    )

    assert report["ok"] is True
    assert report["status"] == "applied"
    assert report["applied"] is True
    backup_dir = Path(report["backup_dir"])
    assert (backup_dir / "tracker.db").is_file()
    assert (backup_dir / "manga_db.sqlite").is_file()
    assert (backup_dir / "report.json").is_file()
    saved = json.loads((backup_dir / "report.json").read_text(encoding="utf-8"))
    assert saved["status"] == "applied"
    assert report["verification"]["ok"] is True
    assert report["verification"]["foreign_key_check_errors"] == 0

    con = sqlite3.connect(target)
    con.row_factory = sqlite3.Row
    try:
        title = con.execute(
            "SELECT t.id, t.canonical_series_id, s.uid FROM translator_titles t "
            "JOIN series s ON s.id = t.canonical_series_id"
        ).fetchone()
        assert (title["id"], title["canonical_series_id"], title["uid"]) == (3, 10, "series-uid-1")

        chapter = con.execute(
            "SELECT c.id, c.canonical_chapter_id, ch.uid FROM translator_chapters c "
            "JOIN chapters ch ON ch.id = c.canonical_chapter_id"
        ).fetchone()
        assert (chapter["id"], chapter["canonical_chapter_id"], chapter["uid"]) == (7, 100, "chapter-uid-1")

        assert con.execute("SELECT chapter_id, file_path, status FROM pages WHERE id = 11").fetchone()["chapter_id"] == 7
        assert con.execute("SELECT rus_text FROM text_blocks WHERE id = 'block-1'").fetchone()[0] == "Россия"
        assert con.execute("SELECT title_id, rus_word FROM glossary WHERE id = 5").fetchone()["rus_word"] == "Россия"
        assert con.execute("SELECT default_font_size, font_bubble FROM global_settings WHERE id = 1").fetchone()["font_bubble"] == "Font"
        assert con.execute("SELECT COUNT(*) FROM series WHERE id = 10").fetchone()[0] == 1
        assert con.execute("SELECT COUNT(*) FROM chapter_links WHERE translator_chapter_id = 7").fetchone()[0] == 1
        seq = con.execute("SELECT seq FROM sqlite_sequence WHERE name = 'translator_chapters'").fetchone()[0]
        assert seq >= 50
        assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        con.close()


def test_unlinked_title_is_conflict_and_apply_is_refused(tmp_path):
    lib = tmp_path / "library"
    tracker = tmp_path / "tracker.db"
    translator = tmp_path / "translator" / "manga_db.sqlite"
    _make_tracker_db(tracker)
    _make_old_translator_db(translator, lib, unlinked=True)
    target = tmp_path / "scanlate.db"
    backup = tmp_path / "backups"

    dry = merge.merge_databases(tracker, translator, target, backup, lib, apply=False)
    assert dry["ok"] is False
    assert any("не привязан" in c for c in dry["conflicts"])

    applied = merge.merge_databases(tracker, translator, target, backup, lib, apply=True)
    assert applied["applied"] is False
    assert applied["status"] == "conflicts"
    assert not target.exists()
    assert not backup.exists()


def test_path_outside_library_is_conflict(tmp_path):
    tracker, translator, lib = _sources(tmp_path)
    con = sqlite3.connect(translator)
    con.execute("UPDATE pages SET file_path = ? WHERE id = 11", (str(tmp_path / "outside" / "1.png"),))
    con.commit()
    con.close()

    report = merge.merge_databases(
        tracker, translator, tmp_path / "scanlate.db", tmp_path / "backups", lib, apply=False
    )
    assert report["ok"] is False
    assert report["path_violations"]["total"] == 1
    assert report["path_violations"]["items"][0]["path"].endswith("outside\\1.png") or report["path_violations"]["items"][0]["path"].endswith("outside/1.png")


def test_rollback_restores_sources_and_moves_unified_db(tmp_path):
    tracker, translator, lib = _sources(tmp_path)
    target = tmp_path / "scanlate.db"
    backup = tmp_path / "backups"
    report = merge.merge_databases(tracker, translator, target, backup, lib, apply=True)
    backup_dir = Path(report["backup_dir"])

    # Имитируем изменение после объединения.
    con = sqlite3.connect(target)
    con.execute("UPDATE translator_titles SET name = 'changed' WHERE id = 3")
    con.commit()
    con.close()

    result = merge.rollback(backup_dir, tracker_db=tracker, translator_db=translator, target_db=target)
    assert result["ok"] is True
    assert not target.exists()
    assert (backup_dir / "scanlate.db.rolledback").is_file()
    # Исходные БД на месте и не изменены объединением.
    con = sqlite3.connect(translator)
    assert con.execute("SELECT name FROM titles WHERE id = 3").fetchone()[0] == "S"
    con.close()
    con = sqlite3.connect(tracker)
    assert con.execute("SELECT COUNT(*) FROM chapters WHERE id = 100").fetchone()[0] == 1
    con.close()
