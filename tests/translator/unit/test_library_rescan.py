# tests/unit/test_library_rescan.py
# Рескан библиотечной серии не должен падать на UNIQUE chapters.uid, если
# каноническая глава осталась в БД после удаления главы переводчика.

import json

import pytest
from scanlate.translator import config
from scanlate.translator.database import db_session, get_db
from scanlate.translator.services.library_canonical import (
    create_translator_chapter,
    create_translator_title,
)
from scanlate.translator.services.library_import import rescan_library_project

pytestmark = pytest.mark.unit


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x89PNG\r\n\x1a\n")


def _make_library_chapter(series_dir, folder_name, uid, number):
    chapter_dir = series_dir / "chapters" / folder_name
    _touch(chapter_dir / "raw" / "001.png")
    _touch(chapter_dir / "raw" / "002.png")
    (chapter_dir / "chapter.json").write_text(
        json.dumps(
            {
                "uid": uid,
                "chapter_number_raw": str(number),
                "number": number,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return chapter_dir


def _delete_translator_chapter(chapter_id):
    with db_session() as cur:
        cur.execute("DELETE FROM chapter_links WHERE translator_chapter_id = ?", (chapter_id,))
        cur.execute("DELETE FROM translator_chapters WHERE id = ?", (chapter_id,))


def _count(sql, params=()):
    with get_db() as conn:
        return conn.execute(sql, params).fetchone()[0]


def test_rescan_relinks_orphan_canonical_chapter(tmp_path):
    root = config.get_library_root()
    series_dir = root / "series" / "Rescan Test"
    chapter_dir = _make_library_chapter(series_dir, "Глава 001", "uid-chapter-1", 1)

    with db_session() as cur:
        title_id, _series_id, title_uid = create_translator_title(
            cur, "Rescan Test", str(series_dir), "uid-series-rescan"
        )
        chapter_id, canonical_id, chapter_uid = create_translator_chapter(
            cur, title_id, "1", str(chapter_dir), "uid-chapter-1"
        )

    # Имитируем удаление главы из переводчика: каноническая глава и sidecar остаются.
    _delete_translator_chapter(chapter_id)
    assert _count("SELECT COUNT(*) FROM translator_chapters WHERE title_id = ?", (title_id,)) == 0
    assert _count("SELECT COUNT(*) FROM chapters WHERE id = ?", (canonical_id,)) == 1

    result = rescan_library_project(title_id)
    assert result["added_chapters"] == 1
    assert result["added_pages"] == 2
    assert result["skipped_chapters"] == 0

    assert _count("SELECT COUNT(*) FROM chapters WHERE uid = ?", ("uid-chapter-1",)) == 1
    assert _count("SELECT COUNT(*) FROM translator_chapters WHERE title_id = ?", (title_id,)) == 1
    assert _count(
        "SELECT COUNT(*) FROM chapter_links WHERE chapter_uid = ? AND tracker_chapter_id = ?",
        ("uid-chapter-1", canonical_id),
    ) == 1
    assert _count(
        "SELECT COUNT(*) FROM pages WHERE chapter_id IN "
        "(SELECT id FROM translator_chapters WHERE title_id = ?)",
        (title_id,),
    ) == 2

    # Повторный рескан идемпотентен: ничего не добавляет и не падает.
    again = rescan_library_project(title_id)
    assert again["added_chapters"] == 0
    assert again["skipped_chapters"] == 1
    assert _count(
        "SELECT COUNT(*) FROM pages WHERE chapter_id IN "
        "(SELECT id FROM translator_chapters WHERE title_id = ?)",
        (title_id,),
    ) == 2


def test_create_translator_chapter_stores_date_only_columns(tmp_path):
    """released_at/downloaded_at — Date-колонки, время в них ломает чтение ORM."""
    from datetime import date

    from scanlate.tracker.db import Database
    from scanlate.tracker.models import Chapter

    root = config.get_library_root()
    series_dir = root / "series" / "Date Test"
    with db_session() as cur:
        title_id, _series_id, _uid = create_translator_title(
            cur, "Date Test", str(series_dir), "uid-series-date"
        )
        _chapter_id, canonical_id, _chapter_uid = create_translator_chapter(
            cur, title_id, "1", None, "uid-chapter-date"
        )

    tracker_db = Database(f"sqlite:///{config.DB_PATH.as_posix()}")
    try:
        with tracker_db.session() as session:
            chapter = session.get(Chapter, canonical_id)
            assert chapter is not None
            assert isinstance(chapter.released_at, date)
            assert chapter.downloaded_at == date.today()
    finally:
        tracker_db.dispose()


def test_rescan_prefers_canonical_label_and_updates_sidecar(tmp_path):
    root = config.get_library_root()
    series_dir = root / "series" / "Label Test"
    raw_title = (
        "第2話】テスト - テスト作品 - 【 - サンプル - "
        "テスト用の見出し"
    )
    chapter_dir = series_dir / "chapters" / "Глава 002"
    _touch(chapter_dir / "raw" / "001.png")
    long_sidecar = {
        "uid": "uid-label-2",
        "chapter_number_raw": raw_title,
        "label": "【第2話】テスト",
        "number": 2,
    }
    (chapter_dir / "chapter.json").write_text(
        json.dumps(long_sidecar, ensure_ascii=False), encoding="utf-8"
    )

    with db_session() as cur:
        title_id, _series_id, _uid = create_translator_title(
            cur, "Label Test", str(series_dir), "uid-series-label"
        )
        chapter_id, canonical_id, _chapter_uid = create_translator_chapter(
            cur, title_id, raw_title, str(chapter_dir), "uid-label-2"
        )
        cur.execute(
            "UPDATE chapters SET label = ? WHERE id = ?",
            ("【第2話】テスト", canonical_id),
        )

    assert _count(
        "SELECT chapter_number FROM translator_chapters WHERE id = ?",
        (chapter_id,),
    ) == raw_title

    result = rescan_library_project(title_id)
    assert result["added_chapters"] == 0
    assert result["skipped_chapters"] == 1
    assert _count(
        "SELECT chapter_number FROM translator_chapters WHERE id = ?",
        (chapter_id,),
    ) == "【第2話】テスト"
    updated_sidecar = json.loads((chapter_dir / "chapter.json").read_text(encoding="utf-8"))
    assert updated_sidecar["chapter_number_raw"] == "【第2話】テスト"
