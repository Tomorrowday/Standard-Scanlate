from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from PIL import Image
from sqlalchemy import select

from scanlate.tracker.cleanlist.config import CleanConfig
from scanlate.tracker.cleanlist.projects import ProjectStore
from scanlate.tracker.library import (
    LibraryError,
    clean_garbage,
    delete_stage,
    ensure_chapter_dir,
    ensure_within_root,
    find_garbage,
    get_chapter_library_info,
    list_library,
    rebind_library_root,
    scan_library,
    stage_dir,
)
from scanlate.tracker.models import Chapter, Series

pytestmark = pytest.mark.api


def make_chapter(client):
    series = client.post(
        "/api/series",
        json={
            "title_original": "Тестовая серия",
            "title_ru": "Тестовая серия",
            "source_url": "https://example.com/library-test",
            "platform": "other",
        },
    ).json()
    chapter = client.post(f"/api/series/{series['id']}/chapters", json={"number": 1}).json()
    return series, chapter


def test_config_library_root_env_and_resolve(tmp_path, monkeypatch):
    from scanlate.tracker.config import Config

    root = tmp_path / "lib"
    monkeypatch.setenv("MANGA_LIBRARY_ROOT", str(root))
    cfg = Config.from_env()
    assert cfg.library_root == root.resolve()
    assert cfg.resolve_library_path("series/a") == (root / "series" / "a").resolve()
    with pytest.raises(ValueError):
        Config(base_dir=tmp_path, data_dir=tmp_path / "data", db_url="sqlite:///:memory:").resolve_library_path("../escape")


def test_uids_assigned_and_library_lazy_chapter(client):
    series, chapter = make_chapter(client)
    assert series["uid"] and chapter["uid"]
    with client.app.state.db.session() as session:
        s = session.get(Series, series["id"])
        c = session.get(Chapter, chapter["id"])
        assert s.uid and c.uid
        assert s.uid != c.uid
        root = client.app.state.config.library_root
        # Папка не создаётся, пока нет артефакта
        assert not (root / "series").exists()
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["folder_exists"] is False
        assert all(not st["present"] for st in info["stages"].values())


def test_attach_raw_copies_into_library_and_delete_stage(client, tmp_path):
    series, chapter = make_chapter(client)
    source = tmp_path / "my-raw"
    source.mkdir()
    Image.new("RGB", (10, 10), "white").save(source / "001.png")
    Image.new("RGB", (10, 10), "white").save(source / "002.png")

    attached = client.post(
        f"/api/chapters/{chapter['id']}/attach-raw", json={"path": str(source)}
    )
    assert attached.status_code == 200, attached.text
    data = attached.json()
    root = client.app.state.config.library_root.resolve()
    raw_dir = Path(data["raw_path"])
    assert raw_dir.is_relative_to(root)
    assert raw_dir.name == "raw"
    assert data["raw_pages"] == 2
    assert (raw_dir / "001.png").is_file()
    assert (raw_dir / "002.png").is_file()
    # Исходник не удалён, library содержит sidecar, обычных файлов манифеста нет
    assert (source / "001.png").is_file()
    assert not (raw_dir / "manifest.json").exists()
    assert (raw_dir.parent / "chapter.json").is_file()

    # raw_state и sidecar
    with client.app.state.db.session() as session:
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["raw"]["present"] is True
        assert info["stages"]["raw"]["files"] == 2
        assert info["folder_exists"] is True
        sidecar = json.loads((raw_dir.parent / "chapter.json").read_text(encoding="utf-8"))
        assert sidecar["stages"]["raw"] is True
        assert sidecar["tracker_chapter_id"] == chapter["id"]

        # Привязка папки сразу подключает главу к переводу без апскейла.
        from scanlate.translator.models import Page as TranslatorPage
        from scanlate.translator.models import TranslatorChapter

        tch = session.scalar(
            select(TranslatorChapter).where(
                TranslatorChapter.canonical_chapter_id == chapter["id"]
            )
        )
        assert tch is not None
        pages = list(
            session.scalars(
                select(TranslatorPage).where(TranslatorPage.chapter_id == tch.id)
            ).all()
        )
        assert [Path(p.file_path).name for p in pages] == ["001.png", "002.png"]
        assert all(Path(p.file_path).parent == raw_dir for p in pages)

        # Удаление raw чистит папку и поля, не трогая флаги трекера
        chapter_row = session.get(Chapter, chapter["id"])
        chapter_row.downloaded = True
        session.flush()
        result = delete_stage(session, root, chapter["id"], "raw", dry_run=True)
        assert result["files"] == 2
        assert result["removed"] is True
        assert (raw_dir / "001.png").is_file()
        result = delete_stage(session, root, chapter["id"], "raw")
        assert result["freed_bytes"] > 0
        assert result["removed"] is True
        assert not raw_dir.exists()
        assert chapter_row.raw_path is None
        assert chapter_row.raw_status == "none"
        assert chapter_row.raw_pages is None
        assert chapter_row.downloaded is True
        assert chapter_row.translated is False
        sidecar = json.loads((raw_dir.parent / "chapter.json").read_text(encoding="utf-8"))
        assert sidecar["stages"]["raw"] is False


def test_stage_presence_and_delete_retouch_upscale_final(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        for stage in ("raw", "retouch", "upscale", "final"):
            d = cdir / stage
            d.mkdir(exist_ok=True)
            (d / "001.png").write_bytes(b"png")
        info = get_chapter_library_info(session, root, chapter["id"])
        for stage in ("raw", "retouch", "upscale", "final"):
            assert info["stages"][stage]["present"] is True
            assert info["stages"][stage]["files"] == 1
            assert info["stages"][stage]["bytes"] == 3
        assert info["total_bytes"] == 12

        for stage in ("retouch", "upscale", "final"):
            result = delete_stage(session, root, chapter["id"], stage)
            assert result["removed"] is True
            assert not (cdir / stage).exists()
        assert (cdir / "raw" / "001.png").is_file()
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["raw"]["present"] is True
        assert info["stages"]["final"]["present"] is False


def test_ensure_within_root_blocks_escape(tmp_path):
    root = tmp_path / "lib"
    root.mkdir()
    with pytest.raises(LibraryError):
        ensure_within_root(root / ".." / "outside.png", root)
    assert ensure_within_root("series/x", root) == (root / "series" / "x").resolve()


def test_readded_chapter_adopts_orphan_folder_and_is_downloaded(client, tmp_path):
    series, chapter = make_chapter(client)
    source = tmp_path / "orphan-source"
    source.mkdir()
    Image.new("RGB", (10, 10), "white").save(source / "001.png")
    Image.new("RGB", (10, 10), "white").save(source / "002.png")
    attached = client.post(
        f"/api/chapters/{chapter['id']}/attach-raw", json={"path": str(source)}
    ).json()
    raw_dir = Path(attached["raw_path"])
    chapter_dir = raw_dir.parent
    old_uid = chapter["uid"]
    assert chapter_dir.name == "Глава 001"

    # Удаляем главу из БД, папку не трогаем.
    assert client.delete(f"/api/chapters/{chapter['id']}").status_code == 200
    assert (raw_dir / "001.png").is_file()

    # Глава снова появляется (например, после проверки источника) с новым id/UID.
    recreated = client.post(f"/api/series/{series['id']}/chapters", json={"number": 1}).json()
    assert recreated["uid"] != old_uid

    detail = client.get(f"/api/series/{series['id']}").json()
    healed = next(item for item in detail["chapters"] if item["id"] == recreated["id"])
    assert healed["raw_status"] == "ready"
    assert healed["downloaded"] is True
    assert healed["uid"] == old_uid
    assert Path(healed["raw_path"]) == raw_dir
    # Дубль папки «Глава 001 (2)» не создаётся.
    assert sorted(p.name for p in chapter_dir.parent.iterdir()) == ["Глава 001"]
    sidecar = json.loads((chapter_dir / "chapter.json").read_text(encoding="utf-8"))
    assert sidecar["tracker_chapter_id"] == recreated["id"]
    assert sidecar["uid"] == old_uid
    info = client.get(f"/api/library/chapters/{recreated['id']}").json()
    assert info["stages"]["raw"]["present"] is True


def test_open_chapter_folder_endpoint(client, tmp_path, monkeypatch):
    series, chapter = make_chapter(client)
    source = tmp_path / "open-folder-source"
    source.mkdir()
    Image.new("RGB", (8, 8), "white").save(source / "001.png")
    attached = client.post(
        f"/api/chapters/{chapter['id']}/attach-raw", json={"path": str(source)}
    ).json()
    opened = []
    monkeypatch.setattr(
        "scanlate.tracker.stitch_api._open_in_explorer",
        lambda path: opened.append(Path(path)),
    )
    response = client.post(f"/api/chapters/{chapter['id']}/open-folder")
    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True
    assert opened == [Path(attached["raw_path"])]


def test_cleanlist_replaces_raw_and_marks_retouch(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        raw = cdir / "raw"
        raw.mkdir()
        Image.new("RGB", (20, 30), "white").save(raw / "001.png")
        Image.new("RGB", (20, 30), "white").save(raw / "002.png")
        uid = c.uid

    clean_cfg = CleanConfig.from_app_config(client.app.state.config)
    store = ProjectStore(clean_cfg)
    pid = store._pid(f"library:{uid}")
    project = store.get_project(pid)
    assert project["page_count"] == 2
    assert project["output_dir"] == str(cdir / "raw")

    image = Image.new("RGB", (20, 30), "gray")
    meta = store.save_result_image(
        pid,
        store.resolve(pid),
        0,
        image,
        {"dilate": 4, "context": 128, "max_side": 1600},
        "mask-hash",
    )
    assert meta["output"] == "001.png"
    assert (cdir / "raw" / "001.png").is_file()
    assert not (cdir / "retouch").exists()
    assert (clean_cfg.state_dir / pid / "manifest.json").is_file()
    assert not (cdir / "raw" / "manifest.json").exists()
    assert not (cdir / "raw" / meta["output"]).name.startswith(".")
    sidecar = json.loads((cdir / "chapter.json").read_text(encoding="utf-8"))
    assert sidecar["operations"]["retouch"] is True
    assert sidecar["stages"]["retouch"] is True
    # Изображение-исходник заменено очищенным результатом прямо в raw.
    with Image.open(cdir / "raw" / "001.png") as cleaned:
        assert cleaned.getpixel((10, 10))[0] < 230
    result_path, _project, _name = store.result_file(pid, 0)
    assert result_path == cdir / "raw" / "001.png"
    assert store.ensure_thumb(pid, 0, "result").is_file()
    with client.app.state.db.session() as session:
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["retouch"]["present"] is True
        assert info["statuses"]["cleaned"] is True
        assert info["statuses"]["source_received"] is True


def test_stitch_replaces_pages_in_working_folder(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
    trans = cdir / "translated"
    trans.mkdir()
    Image.new("RGB", (40, 60), "white").save(trans / "002.png")
    Image.new("RGB", (40, 60), "white").save(trans / "003.png")

    response = client.post(
        "/api/stitch",
        json={
            "left": str(trans / "003.png"),
            "right": str(trans / "002.png"),
            "max_side": 0,
            "delete_sources": True,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    out = Path(result["output"])
    # Разворот заменяет исходные страницы в том же рабочем комплекте,
    # отдельной папки final больше нет.
    assert out.parent == trans
    assert out.name == "002-003.png"
    assert out.is_file()
    assert not (trans / "002.png").exists()
    assert not (trans / "003.png").exists()
    assert not (cdir / "final").exists()
    assert result["preserved_originals"] == []


def test_stitch_keeps_source_pages_by_default(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
    trans = cdir / "translated"
    trans.mkdir()
    Image.new("RGB", (40, 60), "white").save(trans / "002.png")
    Image.new("RGB", (40, 60), "white").save(trans / "003.png")

    response = client.post(
        "/api/stitch",
        json={
            "left": str(trans / "003.png"),
            "right": str(trans / "002.png"),
            "max_side": 0,
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert Path(result["output"]).name == "002-003.png"
    assert (trans / "002-003.png").is_file()
    assert (trans / "002.png").is_file()
    assert (trans / "003.png").is_file()
    assert (trans / "002.png").stat().st_size > 0
    assert (trans / "003.png").stat().st_size > 0
    assert sorted(Path(p).name for p in result["preserved_originals"]) == ["002.png", "003.png"]


def test_garbage_find_and_clean(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        (cdir / "raw").mkdir()
        (cdir / "raw" / "manifest.json").write_text("{}", encoding="utf-8")
        (cdir / "raw" / "001.png").write_bytes(b"ok")
        (cdir / "empty").mkdir()
        orphan = root / "series" / "Лишняя серия"
        orphan.mkdir(parents=True)
        (orphan / "x.bin").write_bytes(b"12345")
        tmp_job = root / ".tmp" / "job-99"
        tmp_job.mkdir(parents=True)
        (tmp_job / "part.bin").write_bytes(b"123")
        session.flush()

        report = find_garbage(session, root)
        by_type: dict[str, list[dict]] = {}
        for item in report["items"]:
            by_type.setdefault(item["type"], []).append(item)
        assert any(i["path"].endswith("manifest.json") for i in by_type.get("unexpected_file", []))
        assert any(i["path"].endswith("job-99") for i in by_type.get("tmp", []))
        assert any(i["path"].endswith("Лишняя серия") for i in by_type.get("orphan_series", []))
        assert any(i["path"].endswith("empty") for i in by_type.get("empty_dir", []))

        # dry-run ничего не удаляет
        preview = clean_garbage(session, root, apply=False)
        assert preview["applied"] is False
        assert tmp_job.exists()

        target = [str(tmp_job), str(orphan)]
        res = clean_garbage(session, root, target, apply=True)
        assert res["applied"] is True
        assert res["freed_bytes"] == 8
        assert not tmp_job.exists()
        assert not orphan.exists()
        # Невыбранный мусор остался
        assert (cdir / "raw" / "manifest.json").exists()


def test_rebind_library_root_updates_unified_db(tmp_path, db, config):
    # Готовим единую БД: канонические series/chapters + translator_*/pages в одном файле.
    with db.session() as session:
        series = Series(
            uid="11111111-1111-1111-1111-111111111111",
            title_original="S",
            title_ru="S",
            platform="other",
            source_url="https://example.com/s",
            is_tracked=False,
        )
        session.add(series)
        session.flush()
        chapter = Chapter(
            uid="22222222-2222-2222-2222-222222222222",
            series_id=series.id,
            label="1",
            kind="regular",
            number=1,
        )
        session.add(chapter)
        session.flush()
        cid = chapter.id
        sid = series.id
        chapter.raw_path = str(tmp_path / "old" / "series" / "S" / "chapters" / "Глава 001" / "raw")
        from scanlate.tracker.models import AppSetting

        session.add(AppSetting(key="library_root", value=str(tmp_path / "old")))
    new_root = tmp_path / "new"
    new_root.mkdir()
    old = str(tmp_path / "old")
    db_file = Path(str(config.db_url)[len("sqlite:///"):])
    con = sqlite3.connect(db_file)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute(
        "INSERT INTO translator_titles (id, canonical_series_id, name, folder_path) VALUES (1, ?, 'S', ?)",
        (sid, old + r"\series\S"),
    )
    con.execute(
        "INSERT INTO translator_chapters (id, canonical_chapter_id, title_id, chapter_number, folder_path) "
        "VALUES (1, ?, 1, '1', ?)",
        (cid, old + r"\series\S\chapters\Глава 001\translation"),
    )
    con.execute(
        "INSERT INTO pages (id, chapter_id, page_number, file_path, clean_path) VALUES (1, 1, 1, ?, ?)",
        (
            old + r"\series\S\chapters\Глава 001\translation\001.png",
            old + r"\series\S\chapters\Глава 001\translation\clean\001.png",
        ),
    )
    con.commit()
    con.close()

    preview = rebind_library_root(db_file, old, new_root, apply=False)
    assert preview["applied"] is False
    assert preview["tracker_chapters"] == 1
    assert preview["settings"] == 1
    assert preview["translator_titles"] == 1
    assert preview["translator_chapters"] == 1
    assert preview["translator_pages"] == 1

    # без apply ничего не изменилось
    with db.session() as session:
        assert str(tmp_path / "old") in (session.get(Chapter, cid).raw_path or "")

    applied = rebind_library_root(db_file, old, new_root, apply=True)
    assert applied["applied"] is True
    with db.session() as session:
        raw_path = session.get(Chapter, cid).raw_path
        assert raw_path == str(new_root / "series" / "S" / "chapters" / "Глава 001" / "raw")
    con = sqlite3.connect(db_file)
    title_path = con.execute("SELECT folder_path FROM translator_titles WHERE id=1").fetchone()[0]
    chapter_path = con.execute("SELECT folder_path FROM translator_chapters WHERE id=1").fetchone()[0]
    file_path, clean_path = con.execute("SELECT file_path, clean_path FROM pages WHERE id=1").fetchone()
    con.close()
    assert title_path == str(new_root / "series" / "S")
    assert chapter_path.endswith(r"Глава 001\translation")
    assert file_path.endswith(r"001.png")
    assert clean_path.endswith(r"clean\001.png")
    assert all(str(new_root) in p for p in (title_path, chapter_path, file_path, clean_path))


def test_library_api_endpoints(client, tmp_path):
    assert client.get("/api/library/summary").status_code == 200
    series, chapter = make_chapter(client)
    source = tmp_path / "raw-source"
    source.mkdir()
    Image.new("RGB", (8, 8), "white").save(source / "001.png")
    client.post(f"/api/chapters/{chapter['id']}/attach-raw", json={"path": str(source)})
    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["stages"]["raw"]["present"] is True
    preview = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/raw/delete", json={"confirm": False}
    ).json()
    assert preview["dry_run"] is True
    assert preview["preview"]["files"] == 1
    deleted = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/raw/delete", json={"confirm": True}
    ).json()
    assert deleted["result"]["removed"] is True
    garbage = client.get("/api/library/garbage").json()
    assert "items" in garbage


def test_consolidate_legacy_stage_dirs_into_raw(client):
    from scanlate.library import consolidate_all_source_dirs

    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        (cdir / "raw").mkdir()
        (cdir / "raw" / "001.jpg").write_bytes(b"old-raw")
        (cdir / "upscale").mkdir()
        (cdir / "upscale" / "001.png").write_bytes(b"upscaled")
        c.raw_path = str(cdir / "upscale")
        session.flush()

    with client.app.state.db.session() as session:
        report = consolidate_all_source_dirs(session, root)
        assert report["chapters"] == 1
        info = get_chapter_library_info(session, root, chapter["id"])

    cdir = Path(info["folder_path"])
    assert sorted(p.name for p in (cdir / "raw").iterdir()) == ["001.png"]
    assert not (cdir / "upscale").exists()
    assert not (cdir / "retouch").exists()
    assert info["operations"]["upscale"] is True
    assert info["stages"]["upscale"]["present"] is True
    assert info["statuses"]["upscaled"] is True
    assert Path(info["raw_path"] or "").name == "raw"
    sidecar = json.loads((cdir / "chapter.json").read_text(encoding="utf-8"))
    assert sidecar["operations"]["upscale"] is True


def test_stage_delete_preview_warnings_and_flags(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        (cdir / "raw").mkdir()
        (cdir / "raw" / "001.png").write_bytes(b"raw")
        from scanlate.tracker.library import set_sidecar_operation, set_stage_state

        set_sidecar_operation(cdir, "upscale", True, root=root)
        set_stage_state(session, c.uid, "upscale", "ready")

        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["raw"]["status"] == "ready"
        assert info["stages"]["upscale"]["status"] == "ready"
        assert info["stages"]["upscale"]["present"] is True
        assert info["statuses"]["upscaled"] is True

        # «Удаление» отметки апскейла не трогает файлы raw.
        clear = delete_stage(session, root, chapter["id"], "upscale")
        assert clear["removed"] is True
        assert clear["files"] == 0
        assert (cdir / "raw" / "001.png").is_file()
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["upscale"]["present"] is False
        assert info["statuses"]["upscaled"] is False
        assert info["stale_stages"] == []

        preview = delete_stage(session, root, chapter["id"], "raw", dry_run=True)
        assert preview["removed"] is True
        assert preview["files"] == 1
        assert preview["bytes"] == 3
        assert not any("устаревшие" in w for w in preview["warnings"])
        assert any("Папка raw будет удалена" in w for w in preview["warnings"])
        assert (cdir / "raw" / "001.png").is_file()

        deleted = delete_stage(session, root, chapter["id"], "raw")
        assert deleted["freed_bytes"] == 3
        assert not (cdir / "raw").exists()
        assert c.raw_status == "none"
        assert c.raw_path is None
        info = get_chapter_library_info(session, root, chapter["id"])
        assert info["stages"]["raw"]["status"] == "absent"
        assert info["stale_stages"] == []
        assert info["upstream_missing_stages"] == []

    # Глава с флагом апскейла и страницами в raw считается готовой.
    second = client.post(f"/api/series/{series['id']}/chapters", json={"number": 2}).json()
    with client.app.state.db.session() as session:
        from scanlate.tracker.library import set_sidecar_operation, set_stage_state

        c2 = session.get(Chapter, second["id"])
        cdir2 = ensure_chapter_dir(session, root, c2)
        (cdir2 / "raw").mkdir()
        (cdir2 / "raw" / "001.png").write_bytes(b"up")
        set_sidecar_operation(cdir2, "upscale", True, root=root)
        set_stage_state(session, c2.uid, "upscale", "ready")
        info2 = get_chapter_library_info(session, root, second["id"])
        assert info2["stages"]["raw"]["status"] == "ready"
        assert info2["stages"]["upscale"]["status"] == "ready"
        assert info2["statuses"]["source_received"] is True
        assert info2["statuses"]["upscaled"] is True

    # API отдаёт те же статусы
    api_info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert api_info["stale_stages"] == []
    tree = client.get("/api/library").json()
    tree_chapter = next(
        ch for s in tree["series"] for ch in s["chapters"] if ch["chapter_id"] == chapter["id"]
    )
    assert tree_chapter["stale_stages"] == []
    assert tree["disk"] is not None


def test_split_volume_copies_raw_and_propagates_operations(client, tmp_path):
    series = client.post(
        "/api/series",
        json={
            "title_original": "Том-серия",
            "title_ru": "Том-серия",
            "source_url": "https://example.com/volume-test",
            "platform": "other",
        },
    ).json()
    source = tmp_path / "volume-src"
    source.mkdir()
    Image.new("RGB", (12, 12), "white").save(source / "001.png")
    Image.new("RGB", (12, 12), "white").save(source / "002.png")
    imported = client.post(
        "/api/volumes/import",
        json={"series_id": series["id"], "path": str(source), "number": "1"},
    ).json()
    volume = imported["volume"]
    vdir = Path(volume["folder_path"])
    from scanlate.tracker.library import set_sidecar_operation, set_stage_state

    set_sidecar_operation(vdir, "upscale", True, root=Path(client.app.state.config.library_root))
    with client.app.state.db.session() as session:
        from scanlate.tracker.models import Volume

        vol_row = session.get(Volume, volume["volume_id"])
        set_stage_state(session, vol_row.uid, "upscale", "ready")

    split = client.post(
        f"/api/volumes/{volume['volume_id']}/split",
        json={
            "markers": [{"number": "1", "start_page": 0}],
            "confirm": True,
            "translation_mode": "auto",
        },
    )
    assert split.status_code == 200, split.text
    data = split.json()
    assert data["chapters"][0]["action"] == "create"
    chapter_id = data["chapters"][0]["chapter_id"]

    info = client.get(f"/api/library/chapters/{chapter_id}").json()
    assert info["stages"]["raw"]["present"] is True
    assert (Path(info["folder_path"]) / "raw").is_dir()
    assert not (Path(info["folder_path"]) / "upscale").exists()
    assert info["stages"]["upscale"]["present"] is True
    assert info["stages"]["upscale"]["status"] == "ready"
    assert "translation" not in info["stages"]
    assert not (Path(info["folder_path"]) / "translation").exists()
    assert info["stale_stages"] == []
    assert info["statuses"]["source_received"] is True
    assert info["statuses"]["upscaled"] is True

    with client.app.state.db.session() as session:
        chapter = session.get(Chapter, chapter_id)
        assert chapter.downloaded is True
        assert chapter.raw_status == "ready"
        assert chapter.raw_pages == 2
        assert Path(chapter.raw_path or "").name == "raw"

    # Трекер не предлагает заново скачивать raw: глава считается готовой.
    detail = client.get(f"/api/series/{series['id']}").json()
    tracker_chapter = next(c for c in detail["chapters"] if c["id"] == chapter_id)
    assert tracker_chapter["raw_status"] == "ready"
    assert Path(tracker_chapter["raw_path"]).name == "raw"


def test_cache_overview_and_clear_per_chapter_and_tmp(client):
    from scanlate.tracker.library import thumb_cache_pid

    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    thumbs = client.app.state.config.data_dir / "cleanlist" / "thumbs"
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        uid = c.uid
    assert uid
    pid = thumb_cache_pid(uid)
    chapter_thumbs = thumbs / pid
    chapter_thumbs.mkdir(parents=True)
    (chapter_thumbs / "original_0000_1_2.jpg").write_bytes(b"12345")
    other_thumbs = thumbs / "otherproject"
    other_thumbs.mkdir(parents=True)
    (other_thumbs / "x.jpg").write_bytes(b"123")
    tmp_job = root / ".tmp" / "job-7"
    tmp_job.mkdir(parents=True)
    (tmp_job / "part.bin").write_bytes(b"1234567")

    overview = client.get("/api/library/cache").json()
    assert overview["thumbnails"]["files"] == 2
    assert overview["thumbnails"]["bytes"] == 8
    assert overview["tmp"]["files"] == 1
    assert overview["tmp"]["bytes"] == 7

    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["cache"]["files"] == 1
    assert info["cache"]["bytes"] == 5

    # Предпросмотр не удаляет файлы
    preview = client.post(
        "/api/library/cache/clean",
        json={"target": "thumbs", "chapter_id": chapter["id"], "confirm": False},
    ).json()
    assert preview["dry_run"] is True
    assert preview["preview"]["files"] == 1
    assert preview["preview"]["bytes"] == 5
    assert chapter_thumbs.exists()

    # Подтверждение удаляет только кэш этой главы
    result = client.post(
        "/api/library/cache/clean",
        json={"target": "thumbs", "chapter_id": chapter["id"], "confirm": True},
    ).json()
    assert result["result"]["freed_bytes"] == 5
    assert not chapter_thumbs.exists()
    assert (other_thumbs / "x.jpg").is_file()

    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["cache"]["files"] == 0

    # Очистка .tmp
    tmp_preview = client.post(
        "/api/library/cache/clean", json={"target": "tmp", "confirm": False}
    ).json()
    assert tmp_preview["preview"]["files"] == 1
    assert tmp_job.exists()
    tmp_result = client.post(
        "/api/library/cache/clean", json={"target": "tmp", "confirm": True}
    ).json()
    assert tmp_result["result"]["freed_bytes"] == 7
    assert not tmp_job.exists()
    assert root.joinpath(".tmp").exists()

    # Очистка всех миниатюр
    cleared = client.post(
        "/api/library/cache/clean", json={"target": "thumbs", "confirm": True}
    ).json()
    assert cleared["result"]["freed_bytes"] == 3
    assert not other_thumbs.exists()
    assert thumbs.exists()


def test_trash_first_setting_moves_stage_and_garbage_to_trash(client):
    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
        upscale = cdir / "upscale"
        upscale.mkdir()
        (upscale / "001.png").write_bytes(b"upscaled")

    # По умолчанию выключено.
    settings = client.get("/api/settings").json()
    assert settings["delete_to_trash"] is False
    updated = client.patch("/api/settings", json={"delete_to_trash": True}).json()
    assert updated["delete_to_trash"] is True

    preview = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/upscale/delete",
        json={"confirm": False, "dry_run": True},
    ).json()["preview"]
    assert preview["to_trash"] is True
    assert any("корзину" in w for w in preview["warnings"])
    assert upscale.exists()

    deleted = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/upscale/delete",
        json={"confirm": True},
    ).json()["result"]
    assert deleted["removed"] is True
    assert not upscale.exists()
    trashed_path = Path(deleted["trashed_path"])
    assert trashed_path.is_dir()
    assert (trashed_path / "001.png").is_file()
    assert trashed_path.is_relative_to(root / ".trash")

    # Мусор при включённой настройке тоже уходит в корзину.
    tmp_job = root / ".tmp" / "job-trash"
    tmp_job.mkdir(parents=True)
    (tmp_job / "part.bin").write_bytes(b"12345")
    garbage_preview = client.post(
        "/api/library/garbage/clean", json={"paths": [str(tmp_job)], "confirm": False}
    ).json()
    assert garbage_preview["to_trash"] is True
    garbage_result = client.post(
        "/api/library/garbage/clean", json={"paths": [str(tmp_job)], "confirm": True}
    ).json()
    assert garbage_result["trashed_bytes"] == 5
    assert not tmp_job.exists()

    trash = client.get("/api/library/trash").json()
    assert trash["entries"] == 2
    assert trash["files"] == 2
    assert trash["bytes"] == 13
    tree = client.get("/api/library").json()
    assert tree["cache"]["trash"]["entries"] == 2

    empty_preview = client.post("/api/library/trash/clean", json={"confirm": False}).json()
    assert empty_preview["dry_run"] is True
    assert empty_preview["preview"]["entries"] == 2
    assert trashed_path.exists()
    emptied = client.post("/api/library/trash/clean", json={"confirm": True}).json()["result"]
    assert emptied["freed_bytes"] == 13
    assert client.get("/api/library/trash").json()["files"] == 0


def _link_translator_chapter(db_file: Path, series: dict, chapter: dict, cdir: Path, translation_dir: Path) -> None:
    con = sqlite3.connect(db_file)
    con.execute("PRAGMA foreign_keys=ON")
    con.execute(
        "INSERT INTO translator_titles (id, canonical_series_id, name, folder_path) VALUES (1, ?, 'S', ?)",
        (series["id"], str(cdir.parent.parent)),
    )
    con.execute(
        "INSERT INTO translator_chapters (id, canonical_chapter_id, title_id, chapter_number, folder_path) "
        "VALUES (1, ?, 1, '1', ?)",
        (chapter["id"], str(translation_dir)),
    )
    con.execute(
        "INSERT INTO series_links (series_uid, tracker_series_id, translator_title_id) VALUES (?, ?, 1)",
        (series["uid"], series["id"]),
    )
    con.execute(
        "INSERT INTO chapter_links (chapter_uid, series_uid, tracker_chapter_id, translator_chapter_id) "
        "VALUES (?, ?, ?, 1)",
        (chapter["uid"], series["uid"], chapter["id"]),
    )
    con.execute(
        "INSERT INTO pages (id, chapter_id, page_number, file_path, clean_path, status) "
        "VALUES (1, 1, 1, ?, ?, 'done')",
        (str(translation_dir / "001.png"), str(translation_dir / "clean" / "001.png")),
    )
    con.execute(
        "INSERT INTO text_blocks (id, page_id, rus_text) VALUES ('block-1', 1, 'Привет')"
    )
    con.commit()
    con.close()


def test_translation_legacy_protection_and_translator_stage_delete(client, tmp_path, monkeypatch):
    from scanlate.translator import config as translator_config
    from scanlate.translator import database as translator_database

    series, chapter = make_chapter(client)
    root = client.app.state.config.library_root.resolve()
    db_file = Path(str(client.app.state.config.db_url)[len("sqlite:///") :])
    monkeypatch.setattr(translator_config, "DB_PATH", db_file)
    monkeypatch.setattr(translator_database, "DB_PATH", db_file)
    monkeypatch.setattr(translator_config, "LIBRARY_ROOT", root)

    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        cdir = ensure_chapter_dir(session, root, c)
    translation_dir = cdir / "translation"
    (translation_dir / "clean").mkdir(parents=True)
    (translation_dir / "translated").mkdir(parents=True)
    (translation_dir / "001.png").write_bytes(b"input-page")
    (translation_dir / "clean" / "001.png").write_bytes(b"clean-page")
    (translation_dir / "translated" / "001.png").write_bytes(b"translated-page")
    _link_translator_chapter(db_file, series, chapter, cdir, translation_dir)

    # Legacy-глава: исходники только в translation (нет raw/retouch/upscale).
    preview = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/translation/delete",
        json={"confirm": False, "dry_run": True},
    ).json()["preview"]
    assert preview["legacy_protected"] is True
    assert preview["requires_legacy_confirmation"] is True
    assert any("Legacy-глава" in w for w in preview["warnings"])

    blocked = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/translation/delete",
        json={"confirm": True},
    )
    assert blocked.status_code == 400
    assert "Legacy-глава" in blocked.json()["detail"]
    assert translation_dir.exists()

    # Удаление clean идёт через единую реализацию и обновляет страницы/БД.
    clean_preview = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/translation_clean/delete",
        json={"confirm": False, "dry_run": True},
    ).json()["preview"]
    assert clean_preview["files"] == 1
    clean_deleted = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/translation_clean/delete",
        json={"confirm": True},
    ).json()["result"]
    assert clean_deleted["removed"] is True
    assert not (translation_dir / "clean").exists()
    assert (translation_dir / "001.png").is_file()
    con = sqlite3.connect(db_file)
    page_row = con.execute("SELECT clean_path, status FROM pages WHERE id = 1").fetchone()
    con.close()
    assert page_row[0] is None
    assert page_row[1] == "done"

    # Полное удаление translation с отдельным подтверждением legacy-главы.
    deleted = client.post(
        f"/api/library/chapters/{chapter['id']}/stages/translation/delete",
        json={"confirm": True, "confirm_legacy": True},
    ).json()["result"]
    assert deleted["removed"] is True
    assert not translation_dir.exists()
    con = sqlite3.connect(db_file)
    assert con.execute("SELECT COUNT(*) FROM translator_chapters WHERE id = 1").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM chapter_links WHERE translator_chapter_id = 1").fetchone()[0] == 0
    con.close()
    with client.app.state.db.session() as session:
        assert session.get(Chapter, chapter["id"]) is not None
