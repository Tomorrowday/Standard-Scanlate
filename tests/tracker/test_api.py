from __future__ import annotations

from datetime import date, timedelta

import pytest

pytestmark = pytest.mark.api


def create_series_via_api(client, **overrides):
    payload = {
        "title_original": "Тестовая манга",
        "title_ru": "Тестовая манга",
        "source_url": "https://sp.manga.nicovideo.jp/comic/10001",
        "notes": "заметка",
    }
    payload.update(overrides)
    response = client.post("/api/series", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def test_health_and_settings(client):
    assert client.get("/api/health").json()["status"] == "ok"
    settings = client.get("/api/settings").json()
    assert settings["check_interval_minutes"] == 60
    assert settings["browser_headless"] is True

    updated = client.patch(
        "/api/settings",
        json={"check_interval_minutes": 5, "browser_headless": False, "raw_dir": "data/custom-raw"},
    ).json()
    assert updated["check_interval_minutes"] == 10  # минимум 10 минут
    assert updated["browser_headless"] is False
    assert updated["raw_dir"] == "data/custom-raw"


def test_series_chapter_statuses_and_dashboard(client):
    series = create_series_via_api(client)
    sid = series["id"]
    assert series["platform"] == "nicovideo"
    assert series["chapters"] == []

    # Дубликат ссылки.
    assert client.post("/api/series", json={"title_original": "X", "source_url": series["source_url"]}).status_code == 409

    first = client.post(f"/api/series/{sid}/chapters", json={"number": 1, "title": "Начало"}).json()
    second = client.post(f"/api/series/{sid}/chapters", json={"number": 2}).json()
    special = client.post(f"/api/series/{sid}/chapters", json={"title": "Экстра"}).json()
    assert first["label"] == "Глава 1 — Начало"
    assert second["label"] == "Глава 2"
    assert special["kind"] == "special"
    assert client.post(f"/api/series/{sid}/chapters", json={"number": 1}).status_code == 409

    # Отмечаем первую переведённой и выложенной, вторую только переведённой.
    r = client.patch(f"/api/chapters/{first['id']}", json={"translated": True})
    assert r.status_code == 200 and r.json()["translated"] is True and r.json()["translated_at"] == date.today().isoformat()
    r = client.patch(f"/api/chapters/{first['id']}", json={"published": True, "published_note": "MangaDex"})
    assert r.json()["published"] is True and r.json()["published_note"] == "MangaDex"
    client.patch(f"/api/chapters/{second['id']}", json={"translated": True})

    dash = client.get("/api/dashboard").json()
    assert dash["stats"]["series"] == 1
    assert dash["stats"]["released"] == 3
    assert dash["stats"]["awaiting_translation"] == 1  # спецвыпуск
    assert dash["stats"]["awaiting_publish"] == 1  # вторая глава
    assert len(dash["awaiting_translation"]) == 1
    assert dash["awaiting_translation"][0]["series_title"] == "Тестовая манга"
    assert dash["awaiting_publish"][0]["number"] == 2.0

    # Снимаем отметку — дата очищается.
    r = client.patch(f"/api/chapters/{first['id']}", json={"translated": False})
    assert r.json()["translated_at"] is None

    detail = client.get(f"/api/series/{sid}").json()
    assert [c["number"] for c in detail["chapters"]] == [2.0, 1.0, None]

    # Ручная дата следующей главы.
    future = (date.today() + timedelta(days=5)).isoformat()
    updated = client.patch(f"/api/series/{sid}", json={"next_release_date": future, "title_ru": "Русское имя"}).json()
    assert updated["next_release_date"] == future
    assert updated["next_release"]["source"] == "manual"
    assert updated["title_ru"] == "Русское имя"

    # Привязка папки с raw вручную.
    raw_dir = client.app.state.config.base_dir / "my-raw" / "ch1"
    raw_dir.mkdir(parents=True)
    (raw_dir / "001.jpg").write_bytes(b"\xff\xd8\xff\xe0test")
    (raw_dir / "002.jpg").write_bytes(b"\xff\xd8\xff\xe0test")
    attached = client.post(f"/api/chapters/{first['id']}/attach-raw", json={"path": str(raw_dir)}).json()
    assert attached["raw_status"] == "ready"
    assert attached["raw_pages"] == 2
    assert attached["raw_source"] == "manual"

    # Проверка ставится в очередь и не дублируется.
    job1 = client.post(f"/api/series/{sid}/check").json()
    job2 = client.post(f"/api/series/{sid}/check").json()
    assert job1["id"] == job2["id"] and job1["status"] == "queued"
    assert client.post(f"/api/jobs/{job1['id']}/retry").status_code == 409

    # Скачивание уже привязанной главы запрещено.
    assert client.post(f"/api/chapters/{first['id']}/download").status_code == 409
    # Экранирование ошибок валидации.
    assert client.post(f"/api/series/{sid}/chapters", json={"number": -1}).status_code == 422

    deleted = client.delete(f"/api/chapters/{special['id']}")
    assert deleted.status_code == 200
    assert client.delete(f"/api/series/{sid}").status_code == 200
    assert client.get(f"/api/series/{sid}").status_code == 404
    # После удаления тайтла задача остаётся в журнале, но без привязки.
    jobs = client.get("/api/jobs").json()
    assert jobs[0]["series_id"] is None


def test_unsupported_platform_monitoring(client):
    other = create_series_via_api(client, source_url="https://example.com/manga/1", platform="other")
    assert client.post(f"/api/series/{other['id']}/check").status_code == 400


def test_check_all_only_tracked_supported(client):
    create_series_via_api(client)
    create_series_via_api(
        client,
        title_original="Вторая",
        source_url="https://comic-walker.com/detail/KC_000001_S",
    )
    other = create_series_via_api(client, title_original="Другая", source_url="https://example.com/x", platform="other")
    client.patch(f"/api/series/{other['id']}", json={"is_tracked": False})
    result = client.post("/api/check-all").json()
    assert result["created"] == 2
    assert len(result["jobs"]) == 2
    again = client.post("/api/check-all").json()
    assert again["created"] == 0
    assert {j["id"] for j in again["jobs"]} == {j["id"] for j in result["jobs"]}


def test_import_preview_apply_and_file(client):
    text = (
        "テスト作品A\t\t\t\t\t\t\thttps://yanmaga.jp/comics/test-work-a\n"
        "テスト作品B\t\t   \t\thttps://pocket.shonenmagazine.com/title/01001/episode/100001\n"
        "テスト作品C \t\t\t\t\t12.12\thttps://yanmaga.jp/comics/test-work-c\n"
        "\nИнтересное\n"
        "https://example.com/ignored\n"
    )
    preview = client.post("/api/import/preview", json={"text": text}).json()["candidates"]
    assert len(preview) == 3
    assert all(not item["exists"] for item in preview)
    assert preview[1]["source_url"] == "https://pocket.shonenmagazine.com/title/01001"

    applied = client.post("/api/import/apply", json={"text": text, "enqueue_checks": True}).json()
    assert len(applied["created"]) == 3
    assert applied["skipped"] == []
    assert len(applied["jobs"]) == 3

    preview2 = client.post("/api/import/preview", json={"text": text}).json()["candidates"]
    assert all(item["exists"] for item in preview2)
    applied2 = client.post("/api/import/apply", json={"text": text, "enqueue_checks": True}).json()
    assert applied2["created"] == []
    assert len(applied2["skipped"]) == 3

    # Файл «Онгоинги.txt» в корне проекта.
    (client.app.state.config.base_dir / "Онгоинги.txt").write_text(text, encoding="utf-8-sig")
    file_preview = client.post("/api/import/ongoing/preview").json()
    assert file_preview["filename"] == "Онгоинги.txt"
    assert len(file_preview["candidates"]) == 3
    file_apply = client.post("/api/import/ongoing/apply").json()
    assert file_apply["created"] == []


def test_milestone_check_marks_previous_stages(client):
    series = create_series_via_api(client)
    sid = series["id"]
    today = date.today().isoformat()

    chapter = client.post(f"/api/series/{sid}/chapters", json={"number": 1}).json()
    assert chapter["released"] is True
    assert chapter["downloaded"] is False
    assert chapter["translated"] is False

    # Отметка «Выложена» автоматически ставит скачено, переведено и вышла.
    published = client.patch(f"/api/chapters/{chapter['id']}", json={"published": True}).json()
    assert published["published"] is True
    assert published["translated"] is True
    assert published["downloaded"] is True
    assert published["released"] is True
    assert published["downloaded_at"] == today
    assert published["translated_at"] == today
    assert published["published_at"] == today

    # Снятие одной отметки очищает только её дату.
    cleared = client.patch(f"/api/chapters/{chapter['id']}", json={"downloaded": False}).json()
    assert cleared["downloaded"] is False
    assert cleared["downloaded_at"] is None
    assert cleared["published"] is True

    # Отметка «Скачено» ставит только «Вышла».
    second = client.post(f"/api/series/{sid}/chapters", json={"number": 2, "released": False}).json()
    assert second["released"] is False
    downloaded = client.patch(f"/api/chapters/{second['id']}", json={"downloaded": True}).json()
    assert downloaded["released"] is True
    assert downloaded["released_at"] == today
    assert downloaded["downloaded"] is True
    assert downloaded["translated"] is False

    # Создание главы сразу с переводом/выкладкой тоже проставляет предыдущие этапы.
    third = client.post(f"/api/series/{sid}/chapters", json={"number": 3, "translated": True}).json()
    assert third["released"] is True and third["downloaded"] is True and third["translated"] is True
    fourth = client.post(f"/api/series/{sid}/chapters", json={"number": 4, "published": True}).json()
    assert fourth["released"] and fourth["downloaded"] and fourth["translated"] and fourth["published"]


def test_completed_series_has_no_next_release_forecast(client):
    series = create_series_via_api(client)
    sid = series["id"]
    for number, released_at in ((1, "2026-11-01"), (2, "2026-11-08"), (3, "2026-11-15")):
        client.post(
            f"/api/series/{sid}/chapters",
            json={"number": number, "released_at": released_at},
        )

    ongoing = client.get(f"/api/series/{sid}").json()
    assert ongoing["next_release"] is not None
    assert ongoing["next_release"]["source"] == "forecast"

    completed = client.patch(f"/api/series/{sid}", json={"status": "completed"}).json()
    assert completed["status"] == "completed"
    assert completed["next_release"] is None
    dashboard = client.get("/api/dashboard").json()
    assert all(item["series"]["id"] != sid for item in dashboard["upcoming"])

    # Ручная дата у завершённого тайтла тоже не показывает «следующую главу».
    with_manual = client.patch(
        f"/api/series/{sid}",
        json={"next_release_date": (date.today() + timedelta(days=10)).isoformat()},
    ).json()
    assert with_manual["next_release"] is None


def test_series_update_resets_announcement_on_source_change(client):
    series = create_series_via_api(client)
    updated = client.patch(
        f"/api/series/{series['id']}",
        json={"source_url": "https://yanmaga.jp/comics/test"},
    ).json()
    assert updated["source_url"] == "https://yanmaga.jp/comics/test"
    assert updated["platform"] == "nicovideo"
    assert client.patch(f"/api/series/{series['id']}", json={"title_original": "   "}).status_code == 422


def test_new_platforms_detection_and_urls(client):
    cases = [
        ("https://www.sunday-webry.com/episode/10000000000000000001", "webry", "https://www.sunday-webry.com/episode/10000000000000000001"),
        ("https://kuragebunch.com/episode/10000000000000000002", "kuragebunch", "https://kuragebunch.com/episode/10000000000000000002"),
        ("https://championcross.jp/series/abc123def456/", "championcross", "https://championcross.jp/series/abc123def456"),
        (
            "https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK",
            "6b",
            "https://6b-manga.com/read/01M8ZW1DNRRCMEAVY43NJYX1ZK",
        ),
        (
            "https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E/",
            "6b",
            "https://6b-manga.com/w/01M8ZW1DMXKEZD3E2EN4G5TX8E",
        ),
        (
            "https://shonenjumpplus.com/episode/14369603304938009871?foo=1",
            "jumpplus",
            "https://shonenjumpplus.com/episode/14369603304938009871",
        ),
        (
            "https://tonarinoyj.jp/episode/13932016480028985383?foo=1",
            "tonarinoyj",
            "https://tonarinoyj.jp/episode/13932016480028985383",
        ),
    ]
    for index, (url, platform, normalized) in enumerate(cases):
        created = create_series_via_api(
            client,
            title_original=f"Новый тайтл {index}",
            source_url=url,
            platform=None,
        )
        assert created["platform"] == platform
        assert created["source_url"] == normalized


def test_dismiss_problem_messages_without_deleting_entities(client):
    from scanlate.tracker.models import Job, Series, utcnow

    series = create_series_via_api(client)
    sid = series["id"]
    with client.app.state.db.session() as session:
        item = session.get(Series, sid)
        item.last_check_status = "error"
        item.last_check_error = "Источник недоступен"
        failed = Job(
            type="check_series",
            status="failed",
            series_id=sid,
            message="Ошибка",
            error="Таймаут",
            finished_at=utcnow(),
        )
        session.add(failed)
        session.flush()
        job_id = failed.id

    dashboard = client.get("/api/dashboard").json()
    assert any(p["id"] == sid for p in dashboard["problems"])
    assert any(j["id"] == job_id for j in dashboard["failed_jobs"])

    assert client.delete(f"/api/series/{sid}/check-error").status_code == 200
    assert client.delete(f"/api/jobs/{job_id}").status_code == 200

    dashboard = client.get("/api/dashboard").json()
    assert all(p["id"] != sid for p in dashboard["problems"])
    assert all(j["id"] != job_id for j in dashboard["failed_jobs"])
    assert client.get(f"/api/series/{sid}").status_code == 200
