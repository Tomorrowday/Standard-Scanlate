from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from PIL import Image

from scanlate.core.gpu import GPU_LOCK
from scanlate.tracker.cleanlist.engine import InpaintEngine
from scanlate.tracker.library import ensure_chapter_dir, get_chapter_library_info
from scanlate.tracker.models import Chapter, Series
from scanlate.upscaler.backend import (
    check_version,
    find_upscaler_executable,
    list_devices,
    probe_upscaler,
)
from scanlate.upscaler.config import DEFAULT_PROFILE_FLAGS, UpscalerError
from scanlate.upscaler.runner import build_command, preserve_output_channel_layouts, select_input

pytestmark = pytest.mark.unit


FAKE_BACKEND = r'''
import json
import os
import pathlib
import shutil
import sys
import time

args = sys.argv[1:]
if args == ["--version"]:
    print("mangajanai_upscale 0.10.0-fake")
    sys.exit(0)
if args == ["--list-devices"]:
    print(json.dumps([{"id": "fake-0", "name": "Fake RTX", "vram": 1024}]))
    sys.exit(0)

out = None
positional = []
i = 0
value_opts = {"-o", "-m", "--preset", "--gray-threshold", "--format", "--scale", "--filename", "--progress", "--control"}
while i < len(args):
    a = args[i]
    if a == "-o":
        out = pathlib.Path(args[i + 1])
        i += 2
    elif a in value_opts:
        i += 2
    elif a.startswith("-"):
        i += 1
    else:
        positional.append(pathlib.Path(a))
        i += 1
if out is None:
    print("ERROR no output")
    sys.exit(2)
out.mkdir(parents=True, exist_ok=True)
mode = os.environ.get("FAKE_UPSCALE_MODE", "normal")
if mode == "fail":
    print("ERROR fake backend failed")
    sys.stdout.flush()
    sys.exit(1)
if mode == "slow":
    for p in positional:
        print(f"{p}: 10x10 gray, 2.000x, chain 1: fake.onnx")
        print(f"{p}: waiting")
        sys.stdout.flush()
        time.sleep(30)
        break
    sys.exit(0)
for idx, p in enumerate(positional):
    if mode == "partial" and idx > 0:
        break
    print(f"{p}: 10x10 gray, 2.000x, chain 1: fake.onnx")
    sys.stdout.flush()
    target = out / (p.stem + ".png")
    shutil.copyfile(p, target)
    print(f"save image: {target}")
    print("PROGRESS=postprocess_worker_image")
    sys.stdout.flush()
    if mode == "slow_ok":
        time.sleep(0.5)
sys.exit(0)
'''


@pytest.fixture
def fake_exe(tmp_path: Path, monkeypatch) -> Path:
    script = tmp_path / "fake_mangajanai.py"
    script.write_text(FAKE_BACKEND, encoding="utf-8")
    monkeypatch.setenv("MANGA_UPSCALER_EXE", str(script))
    monkeypatch.setenv("MANGA_UPSCALER_MODELS_DIR", "")
    return script


def make_chapter(client) -> tuple[dict, dict]:
    series = client.post(
        "/api/series",
        json={
            "title_original": "Тестовая серия",
            "title_ru": "Тестовая серия",
            "source_url": "https://example.com/upscale-test",
            "platform": "other",
        },
    ).json()
    chapter = client.post(f"/api/series/{series['id']}/chapters", json={"number": 1}).json()
    return series, chapter


def attach_raw(client, chapter_id: int, tmp_path: Path, names=("001.png", "002.png")) -> Path:
    source = tmp_path / f"source-{chapter_id}"
    source.mkdir(exist_ok=True)
    for name in names:
        Image.new("RGB", (12, 18), "white").save(source / name)
    response = client.post(f"/api/chapters/{chapter_id}/attach-raw", json={"path": str(source)})
    assert response.status_code == 200, response.text
    return Path(response.json()["raw_path"])


def wait_job(client, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        payload = client.get("/api/upscale/jobs/current").json()
        last = payload["job"]
        if last and not last["active"] and not payload.get("queue"):
            return last
        time.sleep(0.05)
    raise AssertionError(f"Задача апскейла не завершилась вовремя: {last}")


def wait_until(predicate, timeout: float = 15.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = predicate()
        if last:
            return last
        time.sleep(0.05)
    raise AssertionError(f"Условие не выполнилось вовремя: {last}")


def test_backend_discovery_and_probe(fake_exe, tmp_path, monkeypatch):
    assert find_upscaler_executable() == fake_exe.resolve()
    assert check_version(fake_exe) == "0.10.0"
    devices = list_devices(fake_exe)
    assert devices and devices[0]["name"] == "Fake RTX"

    info = probe_upscaler()
    assert info["available"] is True
    assert info["version"] == "0.10.0"
    assert info["device"] == "Fake RTX"
    assert info["error"] is None

    missing = tmp_path / "missing.exe"
    monkeypatch.setenv("MANGA_UPSCALER_EXE", str(missing))
    assert find_upscaler_executable() is None
    info_missing = probe_upscaler()
    assert info_missing["available"] is False
    assert info_missing["error"]


def test_default_profile_command():
    command = build_command(
        Path("mangajanai_upscale.exe"),
        [Path("raw/001.jpg"), Path("raw/002.jpg")],
        Path(".tmp/job-1"),
        model_dirs=[Path("models-a")],
    )
    assert command[0].endswith("mangajanai_upscale.exe")
    assert command[1:3] == ["raw\\001.jpg", "raw\\002.jpg"] or command[1:3] == ["raw/001.jpg", "raw/002.jpg"]
    assert "-o" in command and command[command.index("-o") + 1].endswith("job-1")
    joined = " ".join(command)
    for flag in DEFAULT_PROFILE_FLAGS:
        assert flag in command, flag
    assert "--no-config" in joined and "--preset manga" in joined
    assert "--gray-threshold 1" in joined
    assert "--format png --scale 2 --filename %filename% --overwrite" in joined
    assert "--progress lines --control stdin" in joined
    assert "-m" in command and command[-1].endswith("models-a")


def test_preserve_output_channel_layouts_restores_rgba_and_grayscale(tmp_path):
    inputs = tmp_path / "in"
    outputs = tmp_path / "out"
    inputs.mkdir()
    outputs.mkdir()

    color = Image.new("RGBA", (16, 16), (240, 240, 240, 255))
    color.paste((220, 30, 90, 255), (2, 2, 8, 8))
    color.save(inputs / "001.png")
    gray = Image.new("RGBA", (16, 16), (180, 180, 180, 255))
    gray.save(inputs / "002.png")

    # Бэкенд вернул цветную страницу как RGB, а серую — как L.
    color.convert("RGB").save(outputs / "001.png")
    gray.convert("L").save(outputs / "002.png")

    preserve_output_channel_layouts([inputs / "001.png", inputs / "002.png"], outputs)

    with Image.open(outputs / "001.png") as result:
        assert result.mode == "RGBA"
        assert result.getpixel((4, 4))[3] == 255
    with Image.open(outputs / "002.png") as result:
        assert result.mode == "L"


def test_select_input_uses_raw_and_falls_back_to_legacy(tmp_path):
    chapter = tmp_path / "chapter"
    raw = chapter / "raw"
    raw.mkdir(parents=True)
    Image.new("RGB", (8, 8), "white").save(raw / "001.jpg")
    Image.new("RGB", (8, 8), "white").save(raw / "002.jpg")
    selected = select_input(chapter)
    assert selected["stage"] == "raw"
    assert [p.name for p in selected["files"]] == ["001.jpg", "002.jpg"]
    assert selected["retouch_complete"] is True

    # Старый том без raw: читаем legacy-папку upscale как fallback.
    legacy = tmp_path / "legacy"
    (legacy / "upscale").mkdir(parents=True)
    Image.new("RGB", (8, 8), "white").save(legacy / "upscale" / "001.png")
    selected = select_input(legacy)
    assert selected["stage"] == "upscale"
    assert [p.name for p in selected["files"]] == ["001.png"]

    # Без исходников — нет входа.
    empty = tmp_path / "empty-chapter"
    empty.mkdir()
    assert select_input(empty)["stage"] is None


def test_gpu_lock_shared_with_retouch_and_translator():
    engine = InpaintEngine(Path("."))
    assert engine._lock is GPU_LOCK
    from scanlate.translator.ml.models import ml

    assert ml.lock is GPU_LOCK


def test_upscaler_system_and_chapters_api(client, tmp_path, fake_exe):
    system = client.get("/api/upscale/system").json()
    assert system["available"] is True
    assert system["version"] == "0.10.0"
    assert system["device"] == "Fake RTX"
    assert "--preset" in system["profile_args"]

    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.jpg", "002.jpg"))
    chapter_data = client.get("/api/upscale/chapters").json()
    item = next(c for c in chapter_data["chapters"] if c["chapter_id"] == chapter["id"])
    assert item["input_stage"] == "raw"
    assert item["input_pages"] == 2
    assert item["can_upscale"] is True
    assert item["upscale"]["present"] is False
    assert item["input_dir"] == str(raw_dir)

    # Ретушь — это отметка об операции над raw, а не отдельная входная папка.
    from scanlate.library import set_sidecar_operation, set_stage_state

    with client.app.state.db.session() as session:
        c = session.get(Chapter, chapter["id"])
        set_sidecar_operation(raw_dir.parent, "retouch", True, root=Path(client.app.state.config.library_root))
        set_stage_state(session, c.uid, "retouch", "ready")
    item = next(c for c in client.get("/api/upscale/chapters").json()["chapters"] if c["chapter_id"] == chapter["id"])
    assert item["input_stage"] == "raw"
    assert item["retouch_applied"] is True
    assert item["retouch_complete"] is True
    assert item["input_pages"] == 2


def test_upscale_job_success_moves_atomically_and_updates_state(client, tmp_path, fake_exe):
    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.jpg", "002.jpg"))
    chapter_dir = raw_dir.parent
    root = Path(client.app.state.config.library_root)

    job = client.post(f"/api/upscale/chapters/{chapter['id']}/start")
    assert job.status_code == 200, job.text
    payload = job.json()
    assert payload["chapter_id"] == chapter["id"]
    assert payload["input_stage"] == "raw"
    assert payload["total"] == 2
    assert payload["output_dir"] == str(chapter_dir / "raw")
    assert Path(payload["tmp_dir"]) == root / ".tmp" / "job-1"

    done = wait_job(client)
    assert done["status"] == "done", done
    assert done["completed"] == 2
    assert done["progress"] == 1.0
    assert done["error"] is None
    assert done["log_file"] and Path(done["log_file"]).is_file()

    # Результат заменил файлы raw: старые jpg стали png, отдельной папки нет.
    assert not (chapter_dir / "upscale").exists()
    assert sorted(p.name for p in raw_dir.iterdir()) == ["001.png", "002.png"]
    assert all(p.suffix.lower() == ".png" for p in raw_dir.iterdir())
    assert not (root / ".tmp" / "job-1").exists()

    targeted = client.get(f"/api/upscale/chapters/{chapter['id']}").json()["chapter"]
    assert targeted and targeted["upscale"]["present"] is True
    assert targeted["upscale_resolution"] == [12, 18]

    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["stages"]["raw"]["present"] is True
    assert info["stages"]["raw"]["files"] == 2
    assert info["stages"]["upscale"]["present"] is True
    assert info["stages"]["upscale"]["status"] == "ready"
    assert info["statuses"]["upscaled"] is True
    state = info["stage_states"]["upscale"]
    assert state["state"] == "ready"
    assert state["details"]["job_id"] == "job-1"
    assert state["details"]["input_stage"] == "raw"
    assert state["details"]["total_pages"] == 2
    assert state["details"]["preset"] == "manga"
    assert state["details"]["format"] == "png"
    assert state["details"]["scale"] == 2
    sidecar = json.loads((chapter_dir / "chapter.json").read_text(encoding="utf-8"))
    assert sidecar["operations"]["upscale"] is True
    assert sidecar["stages"]["upscale"] is True

    # Повторный запуск заменяет raw только после успеха.
    second = client.post(f"/api/upscale/chapters/{chapter['id']}/start").json()
    assert second["id"] == "job-2"
    done2 = wait_job(client)
    assert done2["status"] == "done"
    assert sorted(p.name for p in raw_dir.iterdir()) == ["001.png", "002.png"]
    assert not (root / ".tmp" / "job-2").exists()


def test_upscale_job_error_writes_stage_state_and_log(client, tmp_path, fake_exe, monkeypatch):
    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.png",))
    chapter_dir = raw_dir.parent
    root = Path(client.app.state.config.library_root)
    monkeypatch.setenv("FAKE_UPSCALE_MODE", "fail")

    response = client.post(f"/api/upscale/chapters/{chapter['id']}/start")
    assert response.status_code == 200
    done = wait_job(client)
    assert done["status"] == "error"
    assert "fake backend failed" in (done["error"] or "")
    assert not (chapter_dir / "upscale").exists()
    assert not (root / ".tmp" / "job-1").exists()
    log_text = Path(done["log_file"]).read_text(encoding="utf-8")
    assert "ERROR fake backend failed" in log_text
    assert "--preset manga" in log_text

    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    state = info["stage_states"]["upscale"]
    assert state["state"] == "failed"
    assert "fake backend failed" in state["details"]["error"]
    assert info["stages"]["upscale"]["present"] is False


def test_upscale_job_partial_output_is_error(client, tmp_path, fake_exe, monkeypatch):
    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.png", "002.png"))
    monkeypatch.setenv("FAKE_UPSCALE_MODE", "partial")
    assert client.post(f"/api/upscale/chapters/{chapter['id']}/start").status_code == 200
    done = wait_job(client)
    assert done["status"] == "error"
    assert "не создал все страницы" in (done["error"] or "")
    assert not (raw_dir.parent / "upscale").exists()


def test_upscale_job_cancel_cleans_tmp_and_state(client, tmp_path, fake_exe, monkeypatch):
    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.png",))
    root = Path(client.app.state.config.library_root)
    monkeypatch.setenv("FAKE_UPSCALE_MODE", "slow")
    job = client.post(f"/api/upscale/chapters/{chapter['id']}/start").json()
    time.sleep(0.3)
    cancel = client.post(f"/api/upscale/jobs/{job['id']}/cancel")
    assert cancel.status_code == 200
    done = wait_job(client)
    assert done["status"] == "cancelled"
    assert not (raw_dir.parent / "upscale").exists()
    assert not (root / ".tmp" / job["id"]).exists()
    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["stage_states"]["upscale"]["state"] == "cancelled"


def test_upscale_single_active_job_and_delete_guard(client, tmp_path, fake_exe, monkeypatch):
    _, chapter1 = make_chapter(client)
    series2 = client.post(
        "/api/series",
        json={"title_original": "Вторая", "source_url": "https://example.com/upscale-test-2", "platform": "other"},
    ).json()
    chapter2 = client.post(f"/api/series/{series2['id']}/chapters", json={"number": 1}).json()
    attach_raw(client, chapter1["id"], tmp_path, names=("001.png",))
    attach_raw(client, chapter2["id"], tmp_path, names=("001.png",))

    monkeypatch.setenv("FAKE_UPSCALE_MODE", "slow")
    started = client.post(f"/api/upscale/chapters/{chapter1['id']}/start")
    assert started.status_code == 200
    job = started.json()
    # Вторая глава теперь не конфликтует, а встаёт в очередь.
    queued_response = client.post(f"/api/upscale/chapters/{chapter2['id']}/start")
    assert queued_response.status_code == 200
    queued_job = queued_response.json()
    assert queued_job["status"] == "queued"
    current = client.get("/api/upscale/jobs/current").json()
    assert current["job"]["id"] == job["id"]
    assert [item["id"] for item in current["queue"]] == [queued_job["id"]]
    # Повторный запуск той же цели, пока она выполняется/в очереди, запрещён.
    assert client.post(f"/api/upscale/chapters/{chapter1['id']}/start").status_code == 409
    assert client.post(f"/api/upscale/chapters/{chapter2['id']}/start").status_code == 409
    # Удаление этапа во время активной или ожидающей задачи запрещено.
    delete_during = client.post(
        f"/api/upscale/chapters/{chapter1['id']}/delete",
        json={"dry_run": True},
    )
    assert delete_during.status_code == 409
    delete_queued = client.post(
        f"/api/upscale/chapters/{chapter2['id']}/delete",
        json={"dry_run": True},
    )
    assert delete_queued.status_code == 409
    library_delete_during = client.post(
        f"/api/library/chapters/{chapter1['id']}/stages/upscale/delete",
        json={"confirm": False, "dry_run": True},
    )
    assert library_delete_during.status_code == 400
    # Очищаем очередь, затем останавливаем текущую задачу.
    cleared = client.post("/api/upscale/queue/cancel")
    assert cleared.status_code == 200
    assert cleared.json()["cancelled"] == 1
    assert client.get("/api/upscale/jobs/current").json()["queue"] == []
    assert client.post(f"/api/upscale/jobs/{job['id']}/cancel").status_code == 200
    wait_job(client)


def test_upscale_queue_runs_jobs_sequentially(client, tmp_path, fake_exe, monkeypatch):
    _, chapter1 = make_chapter(client)
    series2 = client.post(
        "/api/series",
        json={"title_original": "Очередь", "source_url": "https://example.com/upscale-queue", "platform": "other"},
    ).json()
    chapter2 = client.post(f"/api/series/{series2['id']}/chapters", json={"number": 1}).json()
    attach_raw(client, chapter1["id"], tmp_path, names=("001.png",))
    attach_raw(client, chapter2["id"], tmp_path, names=("001.png",))

    monkeypatch.setenv("FAKE_UPSCALE_MODE", "slow_ok")
    first = client.post(f"/api/upscale/chapters/{chapter1['id']}/start").json()
    assert first["status"] == "running"
    second = client.post(f"/api/upscale/chapters/{chapter2['id']}/start").json()
    assert second["status"] == "queued"
    # Пока первая задача идёт, вторая не запускается.
    time.sleep(0.2)
    current = client.get("/api/upscale/jobs/current").json()
    assert current["job"]["id"] == first["id"]
    assert current["job"]["status"] == "running"
    assert [item["id"] for item in current["queue"]] == [second["id"]]

    def both_done():
        info1 = client.get(f"/api/upscale/chapters/{chapter1['id']}").json()["chapter"]
        info2 = client.get(f"/api/upscale/chapters/{chapter2['id']}").json()["chapter"]
        payload = client.get("/api/upscale/jobs/current").json()
        if (
            info1
            and info1["upscale"]["present"]
            and info2
            and info2["upscale"]["present"]
            and payload["job"]["id"] == second["id"]
            and not payload["job"]["active"]
            and not payload["queue"]
        ):
            return payload
        return None

    done = wait_until(both_done)
    assert done["job"]["status"] == "done"
    assert done["job"]["chapter_id"] == chapter2["id"]
    info2 = client.get(f"/api/upscale/chapters/{chapter2['id']}").json()["chapter"]
    assert info2["stage_state"]["details"]["job_id"] == second["id"]


def test_upscale_start_missing_enqueues_all(client, tmp_path, fake_exe):
    _, chapter1 = make_chapter(client)
    series2 = client.post(
        "/api/series",
        json={"title_original": "Массово", "source_url": "https://example.com/upscale-missing", "platform": "other"},
    ).json()
    chapter2 = client.post(f"/api/series/{series2['id']}/chapters", json={"number": 1}).json()
    attach_raw(client, chapter1["id"], tmp_path, names=("001.png",))
    attach_raw(client, chapter2["id"], tmp_path, names=("001.png",))

    response = client.post("/api/upscale/chapters/start-missing")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert len(payload["enqueued"]) == 2

    def all_done():
        info1 = client.get(f"/api/upscale/chapters/{chapter1['id']}").json()["chapter"]
        info2 = client.get(f"/api/upscale/chapters/{chapter2['id']}").json()["chapter"]
        if info1 and info2 and info1["upscale"]["present"] and info2["upscale"]["present"]:
            current = client.get("/api/upscale/jobs/current").json()
            if not current["job"]["active"] and not current["queue"]:
                return True
        return False

    wait_until(all_done)
    repeat = client.post("/api/upscale/chapters/start-missing").json()
    assert repeat["enqueued"] == []
    assert not any(item["chapter_id"] in (chapter1["id"], chapter2["id"]) for item in repeat["skipped"])


def test_upscale_delete_stage_endpoint_clears_flag_only(client, tmp_path, fake_exe):
    _, chapter = make_chapter(client)
    raw_dir = attach_raw(client, chapter["id"], tmp_path, names=("001.png",))
    assert client.post(f"/api/upscale/chapters/{chapter['id']}/start").status_code == 200
    assert wait_job(client)["status"] == "done"
    assert (raw_dir / "001.png").is_file()
    preview = client.post(f"/api/upscale/chapters/{chapter['id']}/delete", json={"dry_run": True}).json()
    assert preview["dry_run"] is True
    preview_body = preview["preview"]
    assert preview_body["files"] == 0
    assert (raw_dir / "001.png").is_file()
    result = client.post(f"/api/upscale/chapters/{chapter['id']}/delete", json={"confirm": True}).json()
    assert result["dry_run"] is False
    assert result["result"]["removed"] is True
    # Файлы уже в raw и не удаляются — сбрасывается только отметка операции.
    assert (raw_dir / "001.png").is_file()
    info = client.get(f"/api/library/chapters/{chapter['id']}").json()
    assert info["stages"]["upscale"]["present"] is False
    assert "upscale" not in info["stage_states"]
