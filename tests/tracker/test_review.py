from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from scanlate.tracker.library import ensure_chapter_dir
from scanlate.tracker.models import Chapter

pytestmark = pytest.mark.api


def make_review_chapter(client, *, pages: int = 3, with_translated: bool = True):
    series = client.post(
        "/api/series",
        json={
            "title_original": "Тестовая серия",
            "title_ru": "Тестовая серия",
            "source_url": "https://example.com/review-test",
            "platform": "other",
        },
    ).json()
    chapter = client.post(
        f"/api/series/{series['id']}/chapters", json={"number": 1, "title": "Проверка"}
    ).json()
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        row = session.get(Chapter, chapter["id"])
        chapter_dir = ensure_chapter_dir(session, root, row)
        if with_translated:
            translated = chapter_dir / "translated"
            translated.mkdir()
            for index in range(1, pages + 1):
                Image.new("RGB", (20, 30), "white").save(
                    translated / f"{index:03d}.png"
                )
    return series, chapter, chapter_dir


def test_review_chapters_list_detail_and_images(client):
    _series, chapter, chapter_dir = make_review_chapter(client, pages=3)

    listing = client.get("/api/review/chapters")
    assert listing.status_code == 200, listing.text
    data = listing.json()
    assert data["library_root"]
    assert len(data["chapters"]) == 1
    item = data["chapters"][0]
    assert item["chapter_id"] == chapter["id"]
    assert item["series_title"] == "Тестовая серия"
    assert item["label"] == chapter["label"]
    assert item["pages_count"] == 3
    assert item["review"]["status"] == "new"
    assert item["review"]["reviewed_pages"] == 0
    assert item["review"]["issue_pages"] == 0
    assert "/pages/0/thumb" in item["cover_url"]

    detail = client.get(f"/api/review/chapters/{chapter['id']}")
    assert detail.status_code == 200, detail.text
    detail_data = detail.json()
    assert detail_data["chapter"]["chapter_id"] == chapter["id"]
    assert [page["filename"] for page in detail_data["pages"]] == [
        "001.png",
        "002.png",
        "003.png",
    ]
    first_page = detail_data["pages"][0]
    assert first_page["width"] == 20 and first_page["height"] == 30
    assert f"/api/review/chapters/{chapter['id']}/pages/0/image" in first_page["url"]
    assert f"/api/review/chapters/{chapter['id']}/pages/0/thumb" in first_page["thumb_url"]
    assert detail_data["review"]["entries"] == {}

    image = client.get(first_page["url"])
    assert image.status_code == 200
    assert image.content[:8] == b"\x89PNG\r\n\x1a\n"

    thumb = client.get(first_page["thumb_url"])
    assert thumb.status_code == 200
    assert thumb.headers["content-type"].startswith("image/jpeg")
    assert thumb.content[:2] == b"\xff\xd8"

    assert client.get(f"/api/review/chapters/{chapter['id']}/pages/9/image").status_code == 404
    assert client.put(
        f"/api/review/chapters/{chapter['id']}/pages/9",
        json={"status": "ok", "comment": ""},
    ).status_code == 404
    assert client.get("/api/review/chapters/99999").status_code == 404

    # В корне главы review.json — допустимый sidecar, мусором не считается.
    garbage = client.get("/api/library/garbage").json()
    assert all(item["path"] != str(chapter_dir / "review.json") for item in garbage["items"])


def test_review_page_marks_comments_and_chapter_status(client):
    _series, chapter, chapter_dir = make_review_chapter(client, pages=3)
    cid = chapter["id"]
    review_path = chapter_dir / "review.json"

    saved = client.put(
        f"/api/review/chapters/{cid}/pages/0",
        json={"status": "ok", "comment": ""},
    )
    assert saved.status_code == 200, saved.text
    review = saved.json()["review"]
    assert review["status"] == "in_progress"
    assert review["reviewed_pages"] == 1
    assert review["ok_pages"] == 1
    assert review["last_page"] == 0
    assert review["entries"]["001.png"]["status"] == "ok"
    assert review_path.is_file()

    saved = client.put(
        f"/api/review/chapters/{cid}/pages/1",
        json={"status": "issue", "comment": "Опечатка в облачке"},
    )
    assert saved.status_code == 200, saved.text
    review = saved.json()["review"]
    assert review["reviewed_pages"] == 2
    assert review["issue_pages"] == 1
    assert review["entries"]["002.png"]["comment"] == "Опечатка в облачке"
    assert review["last_page"] == 1

    stored = json.loads(review_path.read_text(encoding="utf-8"))
    assert stored["status"] == "in_progress"
    assert stored["pages"]["002.png"]["status"] == "issue"
    assert stored["last_page"] == 1

    done = client.patch(
        f"/api/review/chapters/{cid}", json={"status": "done"}
    )
    assert done.status_code == 200, done.text
    assert done.json()["review"]["status"] == "done"

    # Отметка «Норма» на последней странице не сбрасывает завершённую вычитку.
    last = client.put(
        f"/api/review/chapters/{cid}/pages/2",
        json={"status": "ok", "comment": ""},
    ).json()["review"]
    assert last["status"] == "done"
    assert last["reviewed_pages"] == 3

    # Новая правка после завершения возвращает главу в работу.
    reopened = client.put(
        f"/api/review/chapters/{cid}/pages/1",
        json={"status": "issue", "comment": "Ещё одна правка"},
    ).json()["review"]
    assert reopened["status"] == "in_progress"

    patched = client.patch(
        f"/api/review/chapters/{cid}", json={"last_page": 2}
    ).json()["review"]
    assert patched["last_page"] == 2

    # Комментарий без статуса тоже считается замечанием и сохраняется.
    comment_only = client.put(
        f"/api/review/chapters/{cid}/pages/2",
        json={"status": "unchecked", "comment": "Проверить шрифт"},
    ).json()["review"]
    assert comment_only["entries"]["003.png"]["status"] == ""
    assert comment_only["entries"]["003.png"]["comment"] == "Проверить шрифт"
    assert comment_only["issue_pages"] == 2

    # Снятие отметки и заметки удаляет запись страницы.
    cleared = client.put(
        f"/api/review/chapters/{cid}/pages/2",
        json={"status": "unchecked", "comment": ""},
    ).json()["review"]
    assert "003.png" not in cleared["entries"]

    reset = client.delete(f"/api/review/chapters/{cid}")
    assert reset.status_code == 200, reset.text
    fresh = reset.json()["review"]
    assert fresh["status"] == "new"
    assert fresh["entries"] == {}
    assert fresh["reviewed_pages"] == 0
    assert not review_path.exists()


def test_review_ignores_chapters_without_translated(client):
    _series, chapter, _chapter_dir = make_review_chapter(client, with_translated=False)
    assert client.get("/api/review/chapters").json()["chapters"] == []
    assert client.get(f"/api/review/chapters/{chapter['id']}").status_code == 404
    assert client.patch(
        f"/api/review/chapters/{chapter['id']}", json={"status": "done"}
    ).status_code == 404
