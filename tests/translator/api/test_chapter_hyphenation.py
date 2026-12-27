# tests/translator/api/test_chapter_hyphenation.py
# Принудительное применение режима переносов ко всем баблам главы.

import pytest
from fastapi.testclient import TestClient
from scanlate.translator.database import get_db
from scanlate.translator.main import app

pytestmark = pytest.mark.api


@pytest.fixture
def client():
    return TestClient(app)


def test_apply_hyphenation_updates_only_target_chapter(
    client, make_title, make_chapter, make_page, insert_block
):
    title_id = make_title()
    chapter_id = make_chapter(title_id=title_id, chapter_number="1")
    other_chapter_id = make_chapter(title_id=title_id, chapter_number="2")

    page_1 = make_page(chapter_id=chapter_id, page_number=1)
    page_2 = make_page(chapter_id=chapter_id, page_number=2)
    other_page = make_page(chapter_id=other_chapter_id, page_number=1)

    insert_block(page_1, "c1-p1-b1", min_hyphens=1)
    insert_block(page_1, "c1-p1-b2", min_hyphens=1)
    insert_block(page_2, "c1-p2-b1", min_hyphens=1)
    insert_block(other_page, "c2-p1-b1", min_hyphens=1)

    res = client.post(f"/api/chapters/{chapter_id}/apply-hyphenation?min_hyphens=false")
    assert res.status_code == 200, res.text
    assert res.json() == {"success": True, "updated_count": 3}

    with get_db() as conn:
        rows = {
            r["id"]: r["min_hyphens"]
            for r in conn.execute("SELECT id, min_hyphens FROM text_blocks")
        }
    assert rows["c1-p1-b1"] == 0
    assert rows["c1-p1-b2"] == 0
    assert rows["c1-p2-b1"] == 0
    assert rows["c2-p1-b1"] == 1

    res = client.post(f"/api/chapters/{chapter_id}/apply-hyphenation?min_hyphens=true")
    assert res.status_code == 200, res.text
    assert res.json() == {"success": True, "updated_count": 3}

    with get_db() as conn:
        rows = {
            r["id"]: r["min_hyphens"]
            for r in conn.execute("SELECT id, min_hyphens FROM text_blocks")
        }
    assert rows["c1-p1-b1"] == 1
    assert rows["c1-p2-b1"] == 1
    assert rows["c2-p1-b1"] == 1
