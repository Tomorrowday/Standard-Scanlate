from __future__ import annotations

import pytest

pytestmark = pytest.mark.api


def create_series(client, **overrides):
    payload = {
        "title_original": "Тестовый тайтл",
        "title_ru": "Тестовый тайтл",
        "source_url": "https://sp.manga.nicovideo.jp/comic/20001",
    }
    payload.update(overrides)
    response = client.post("/api/series", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_series_archive_links_and_custom_order(client):
    first = create_series(client)
    second = create_series(
        client,
        title_original="Второй тайтл",
        source_url="https://sp.manga.nicovideo.jp/comic/20002",
        lib_url="https://mangalib.me/first",
        shikimori_url="https://shikimori.io/mangas/196977-kimi-no-kami-ga-kininarun-da",
    )
    third = create_series(
        client,
        title_original="Третий тайтл",
        source_url="https://sp.manga.nicovideo.jp/comic/20003",
    )

    assert second["lib_url"] == "https://mangalib.me/first"
    assert second["shikimori_url"] == "https://shikimori.io/mangas/196977-kimi-no-kami-ga-kininarun-da"
    assert first["archived"] is False
    assert first["sort_order"] < second["sort_order"] < third["sort_order"]

    archived = client.patch(f"/api/series/{first['id']}", json={"archived": True}).json()
    assert archived["archived"] is True
    listed = client.get("/api/series").json()
    assert {item["id"]: item["archived"] for item in listed}[first["id"]] is True

    response = client.put(
        "/api/series/order",
        json={"ids": [third["id"], second["id"], first["id"]]},
    )
    assert response.status_code == 200
    listed = client.get("/api/series").json()
    positions = {item["id"]: item["sort_order"] for item in listed}
    assert [positions[third["id"]], positions[second["id"]], positions[first["id"]]] == [0, 1, 2]

    invalid = client.patch(f"/api/series/{first['id']}", json={"lib_url": "not-a-url"})
    assert invalid.status_code == 422
    invalid_shikimori = client.patch(f"/api/series/{first['id']}", json={"shikimori_url": "not-a-url"})
    assert invalid_shikimori.status_code == 422

    # Shikimori может сменить домен: принимаем любой http(s)-адрес без привязки к .io.
    moved = client.patch(
        f"/api/series/{first['id']}",
        json={"shikimori_url": "https://shikimori.one/mangas/196977-kimi-no-kami-ga-kininarun-da"},
    )
    assert moved.status_code == 200
    assert moved.json()["shikimori_url"].startswith("https://shikimori.one/")


def test_series_cover_upload_saved_in_series_cover_folder(client):
    series = create_series(client, source_url="https://sp.manga.nicovideo.jp/comic/20011")
    sid = series["id"]
    png = b"\x89PNG\r\n\x1a\nfake-cover"
    response = client.post(
        f"/api/series/{sid}/cover",
        files={"file": ("my-cover.png", png, "image/png")},
    )
    assert response.status_code == 200, response.text
    updated = response.json()
    assert updated["cover_url"].startswith(f"/api/series/{sid}/cover")

    root = client.app.state.config.library_root
    cover_files = list(root.rglob("cover/cover.png"))
    assert len(cover_files) == 1
    assert cover_files[0].read_bytes() == png
    assert cover_files[0].parent.parent.name != "chapters"

    fetched = client.get(updated["cover_url"])
    assert fetched.status_code == 200
    assert fetched.content == png

    jpeg = b"\xff\xd8\xff\xe0fake-jpeg"
    replaced = client.post(
        f"/api/series/{sid}/cover",
        files={"file": ("new-cover.jpg", jpeg, "image/jpeg")},
    )
    assert replaced.status_code == 200
    assert not cover_files[0].exists()
    assert len(list(root.rglob("cover/cover.*"))) == 1

    bad = client.post(
        f"/api/series/{sid}/cover",
        files={"file": ("notes.txt", b"text", "text/plain")},
    )
    assert bad.status_code == 400


def test_download_all_raw_enqueues_available_chapters(client):
    series = create_series(client, source_url="https://sp.manga.nicovideo.jp/comic/20021")
    sid = series["id"]
    first = client.post(f"/api/series/{sid}/chapters", json={"number": 1}).json()
    second = client.post(f"/api/series/{sid}/chapters", json={"number": 2}).json()
    assert first["raw_status"] == "none"

    response = client.post(f"/api/series/{sid}/download-all-raw")
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["created"] == 2
    assert data["skipped"] == 0
    assert {job["chapter_id"] for job in data["jobs"]} == {first["id"], second["id"]}
    assert all(job["type"] == "download_chapter" for job in data["jobs"])

    again = client.post(f"/api/series/{sid}/download-all-raw").json()
    assert again["created"] == 0
    assert again["skipped"] == 2
