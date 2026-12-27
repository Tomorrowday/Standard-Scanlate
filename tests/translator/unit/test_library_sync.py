# tests/unit/test_library_sync.py
# Сверка страниц переводчика с файлами raw/clean на диске.

import os

from PIL import Image

import pytest

from scanlate.translator import config
from scanlate.translator.database import db_session, get_db
from scanlate.translator.services.library_canonical import (
    create_translator_chapter,
    create_translator_title,
)
from scanlate.translator.services.library_import import rescan_library_project
from scanlate.translator.services.library_sync import (
    CLEAN_STALE_TOLERANCE_SECONDS,
    sync_chapter_pages,
)
from scanlate.translator.routers.projects_handlers.project_crud import get_project_tree

pytestmark = pytest.mark.unit


def _make_png(path, size=(40, 60), color="white"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")


def _insert_page(chapter_id, number, file_path, clean_path=None, status="raw"):
    with db_session() as cur:
        cur.execute(
            """
            INSERT INTO pages (chapter_id, page_number, file_path, clean_path, status)
            VALUES (?, ?, ?, ?, ?)
            """,
            (chapter_id, number, str(file_path), clean_path, status),
        )
        return int(cur.lastrowid)


def _setup_library_chapter(tmp_path, name="Sync Test"):
    root = config.get_library_root()
    series_dir = root / "series" / name
    chapter_dir = series_dir / "chapters" / "Глава 001"
    chapter_dir.mkdir(parents=True, exist_ok=True)
    with db_session() as cur:
        title_id, _series_id, _uid = create_translator_title(
            cur, name, str(series_dir), f"uid-series-{name}"
        )
        chapter_id, _canonical_id, _chapter_uid = create_translator_chapter(
            cur, title_id, "1", str(chapter_dir), f"uid-chapter-{name}"
        )
    return title_id, chapter_id, chapter_dir


def _page_rows(chapter_id):
    with get_db() as conn:
        return conn.execute(
            "SELECT * FROM pages WHERE chapter_id = ? ORDER BY page_number ASC, id ASC",
            (chapter_id,),
        ).fetchall()


def test_sync_adds_removes_renumbers_and_cascades_blocks(tmp_path, insert_block):
    _title_id, chapter_id, chapter_dir = _setup_library_chapter(tmp_path)
    raw = chapter_dir / "raw"
    for name in ("001.png", "002.png", "003.png"):
        _make_png(raw / name)

    p1 = _insert_page(chapter_id, 1, raw / "001.png")
    p2 = _insert_page(chapter_id, 2, raw / "002.png")
    p3 = _insert_page(chapter_id, 3, raw / "003.png")
    insert_block(p2, "block-on-removed")

    # Ручное удаление страницы 002 и добавление новой 002a на её место.
    (raw / "002.png").unlink()
    _make_png(raw / "002a.png")

    result = sync_chapter_pages(chapter_id)
    assert result["removed_pages"] == 1
    assert result["added_pages"] == 1
    assert result["updated_pages"] == 0

    rows = _page_rows(chapter_id)
    assert [r["page_number"] for r in rows] == [1, 2, 3]
    assert [os.path.basename(r["file_path"]) for r in rows] == [
        "001.png",
        "002a.png",
        "003.png",
    ]
    assert rows[0]["id"] == p1
    assert rows[2]["id"] == p3
    assert all(r["id"] != p2 for r in rows)

    with get_db() as conn:
        blocks = conn.execute(
            "SELECT id FROM text_blocks WHERE page_id = ?", (p2,)
        ).fetchall()
    assert blocks == []


def test_sync_relinks_extension_keeps_blocks_and_clean(tmp_path, insert_block):
    _title_id, chapter_id, chapter_dir = _setup_library_chapter(tmp_path, "Relink Test")
    raw = chapter_dir / "raw"
    clean = chapter_dir / "clean"
    _make_png(raw / "001.png")
    _make_png(clean / "001.png")
    page_id = _insert_page(
        chapter_id, 1, raw / "001.png", str(clean / "001.png"), "cleaned"
    )
    insert_block(page_id, "keep-block")

    # Заменили raw на jpg с тем же именем без расширения; clean новее.
    _make_png(raw / "001.png", size=(80, 120))
    (raw / "001.png").unlink()
    _make_png(raw / "001.jpg", size=(80, 120))
    _make_png(clean / "001.png", size=(80, 120))
    now = 1_700_000_000
    os.utime(raw / "001.jpg", (now, now))
    os.utime(clean / "001.png", (now + 10, now + 10))

    result = sync_chapter_pages(chapter_id)
    assert result["added_pages"] == 0
    assert result["removed_pages"] == 0
    assert result["updated_pages"] == 1

    rows = _page_rows(chapter_id)
    assert len(rows) == 1
    assert rows[0]["id"] == page_id
    assert rows[0]["file_path"].endswith("001.jpg")
    assert rows[0]["clean_path"] == str(clean / "001.png")
    assert rows[0]["status"] == "cleaned"

    with get_db() as conn:
        block = conn.execute(
            "SELECT id FROM text_blocks WHERE id = ?", ("keep-block",)
        ).fetchone()
    assert block is not None


def test_sync_manual_clean_appears_and_stale_clean_is_cleared(tmp_path, insert_block):
    _title_id, chapter_id, chapter_dir = _setup_library_chapter(tmp_path, "Clean Test")
    raw = chapter_dir / "raw"
    clean = chapter_dir / "clean"
    _make_png(raw / "001.png")
    base = 1_700_000_000
    os.utime(raw / "001.png", (base, base))
    page_id = _insert_page(chapter_id, 1, raw / "001.png")
    insert_block(page_id, "block-1")

    # В clean/ вручную положили клин — привязываем и помечаем cleaned.
    _make_png(clean / "001.png")
    os.utime(clean / "001.png", (base + 10, base + 10))
    result = sync_chapter_pages(chapter_id)
    assert result["updated_pages"] == 1
    row = _page_rows(chapter_id)[0]
    assert row["clean_path"] == str(clean / "001.png")
    assert row["status"] == "cleaned"

    # raw заменили позже clean — clean устарел и отвязывается, файл остаётся.
    later = base + 10 + CLEAN_STALE_TOLERANCE_SECONDS + 60
    os.utime(raw / "001.png", (later, later))
    result = sync_chapter_pages(chapter_id)
    assert result["updated_pages"] == 1
    row = _page_rows(chapter_id)[0]
    assert row["clean_path"] is None
    assert row["status"] == "detected"
    assert (clean / "001.png").exists()
    assert result["orphan_files"] == []


def test_sync_reports_orphan_files_without_deleting_them(tmp_path):
    _title_id, chapter_id, chapter_dir = _setup_library_chapter(tmp_path, "Orphan Test")
    raw = chapter_dir / "raw"
    clean = chapter_dir / "clean"
    translated = chapter_dir / "translated"
    _make_png(raw / "001.png")
    _make_png(raw / "002.png")
    _make_png(clean / "002.png")
    _make_png(translated / "002.png")
    _insert_page(chapter_id, 1, raw / "001.png")
    _insert_page(chapter_id, 2, raw / "002.png")

    (raw / "002.png").unlink()
    result = sync_chapter_pages(chapter_id)
    assert result["removed_pages"] == 1
    assert result["orphan_files"] == [
        "clean/002.png",
        "translated/002.png",
    ]
    assert (clean / "002.png").exists()
    assert (translated / "002.png").exists()

    # Пустой raw — ничего не удаляем из БД, только предупреждение.
    (raw / "001.png").unlink()
    result = sync_chapter_pages(chapter_id)
    assert result["removed_pages"] == 0
    assert result["warnings"]
    assert len(_page_rows(chapter_id)) == 1


def test_rescan_project_syncs_pages_and_tree_has_versions(tmp_path):
    title_id, chapter_id, chapter_dir = _setup_library_chapter(tmp_path, "Rescan Sync")
    raw = chapter_dir / "raw"
    _make_png(raw / "001.png")
    _make_png(raw / "002.png")
    _insert_page(chapter_id, 1, raw / "001.png")
    _insert_page(chapter_id, 2, raw / "002.png")

    (raw / "002.png").unlink()
    result = rescan_library_project(title_id)
    assert result["added_chapters"] == 0
    assert result["added_pages"] == 0
    assert result["removed_pages"] == 1
    assert len(_page_rows(chapter_id)) == 1

    tree = get_project_tree(title_id)
    pages = tree["title"]["chapters"][0]["pages"]
    assert len(pages) == 1
    assert pages[0]["source_version"]
    assert pages[0]["clean_version"] is None
