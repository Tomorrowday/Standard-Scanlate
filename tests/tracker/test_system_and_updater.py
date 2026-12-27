from __future__ import annotations

import json
import sqlite3
import urllib.error
import zipfile
from pathlib import Path

import pytest

from types import SimpleNamespace

from scanlate.core.device import cuda_architecture_supported, get_device, device_mode
from scanlate.models_catalog import list_models, models_root
from scanlate.updater import core as updater_core
from scanlate.updater.core import (
    _select_asset,
    apply_pending_update,
    auto_update,
    backup_sqlite_db,
    check_for_update,
    find_uv,
    get_pending,
    is_newer_version,
)

pytestmark = pytest.mark.unit


def test_device_mode_and_cpu_selection(monkeypatch):
    monkeypatch.setenv("MANGA_DEVICE", "cpu")
    assert device_mode() == "cpu"
    assert get_device().type == "cpu"

    monkeypatch.setenv("MANGA_DEVICE", "unknown-value")
    assert device_mode() == "auto"


def test_models_catalog_reports_file_and_directory_status(tmp_path: Path):
    models = tmp_path / "models"
    (models / "detect-bubble").mkdir(parents=True)
    (models / "detect-bubble" / "v3.3.pt").write_bytes(b"weights")
    (models / "clean-lama").mkdir(parents=True)
    (models / "clean-lama" / "anime-manga-big-lama.pt").write_bytes(b"weights")
    # Неполная кастомная OCR-папка: есть config.json, нет весов.
    (models / "ocr" / "manga-ocr-base-CPT").mkdir(parents=True)
    (models / "ocr" / "manga-ocr-base-CPT" / "config.json").write_text("{}", encoding="utf-8")

    by_id = {item["id"]: item for item in list_models(tmp_path)}
    assert by_id["detect-bubble-v3.3"]["installed"] is True
    assert by_id["detect-bubble-v3.3"]["status"] == "ready"
    assert by_id["anime-manga-big-lama"]["installed"] is True
    assert by_id["manga-ocr-base-cpt"]["status"] == "partial"
    assert by_id["manga-ocr-base-cpt"]["installed"] is False
    assert by_id["manga-ocr-base"]["status"] == "missing"
    assert by_id["brush-unet-0.4-896"]["required"] is False
    assert models_root(tmp_path) == (tmp_path / "models").resolve()

    # MANGA_MODELS_DIR переопределяет каталог моделей.
    custom = tmp_path / "other-models"
    assert models_root(tmp_path, models_dir=custom) == custom.resolve()


def _fake_cuda_torch(major: int, minor: int, arch_list: list[str]):
    props = SimpleNamespace(name="Fake GPU", major=major, minor=minor)

    class FakeCuda:
        @staticmethod
        def is_available() -> bool:
            return True

        @staticmethod
        def device_count() -> int:
            return 1

        @staticmethod
        def get_device_properties(_index: int):
            return props

        @staticmethod
        def get_arch_list() -> list[str]:
            return arch_list

    return SimpleNamespace(cuda=FakeCuda)


def test_cuda_architecture_supported_catches_old_gpus():
    archs = ["sm_70", "sm_75", "sm_80", "sm_86", "sm_90", "sm_100", "sm_120"]
    # Pascal (GTX 10xx) не имеет ядер в сборке cu128.
    assert cuda_architecture_supported(_fake_cuda_torch(6, 1, archs)) is False
    # Turing/Ampere поддерживаются.
    assert cuda_architecture_supported(_fake_cuda_torch(7, 5, archs)) is True
    assert cuda_architecture_supported(_fake_cuda_torch(8, 6, archs)) is True
    # Ada (RTX 40xx, sm_89): в списке сборки только sm_86, но cubin совместим вперёд.
    assert cuda_architecture_supported(_fake_cuda_torch(8, 9, archs)) is True
    # Если в сборке нет ни одного sm_8x, Ada не поддерживается.
    assert cuda_architecture_supported(_fake_cuda_torch(8, 9, ["sm_90", "sm_100"])) is False
    # Будущие GPU новее самого свежего cubin — через PTX-совместимость.
    assert cuda_architecture_supported(_fake_cuda_torch(13, 0, archs)) is True


def test_select_asset_prefers_app_archive_over_other_zips():
    assets = [
        {"name": "Standard-Scanlate-models-v1.zip", "browser_download_url": "models"},
        {"name": "Standard-Scanlate-v0.2.0.zip", "browser_download_url": "app"},
        {"name": "Standard-Scanlate-v0.2.0.zip.sha256", "browser_download_url": "sha"},
    ]
    zip_asset, checksum_asset = _select_asset(assets)
    assert zip_asset is not None and zip_asset["name"] == "Standard-Scanlate-v0.2.0.zip"
    assert checksum_asset is not None and checksum_asset["name"].endswith(".sha256")


def test_find_uv_prefers_bundled_portable_copy(tmp_path: Path, monkeypatch):
    local = tmp_path / "tools" / "uv" / "uv.exe"
    local.parent.mkdir(parents=True)
    local.write_bytes(b"uv")
    monkeypatch.setattr("scanlate.updater.core.shutil.which", lambda _name: "uv")
    assert find_uv(tmp_path) == str(local)


def test_version_comparison():
    assert is_newer_version("v0.2.0", "0.1.0")
    assert is_newer_version("1.0.0", "0.9.9")
    assert not is_newer_version("v0.1.0", "0.1.0")
    assert not is_newer_version("0.1.0", "0.1.1")


class _FakeRedirectResponse:
    def __init__(self, url: str):
        self._url = url

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def geturl(self) -> str:
        return self._url


def _project_with_version(tmp_path: Path, version: str = "0.1.0") -> Path:
    root = tmp_path / "project"
    (root / "src" / "scanlate").mkdir(parents=True)
    (root / "src" / "scanlate" / "__init__.py").write_text(
        f'__version__ = "{version}"\n',
        encoding="utf-8",
    )
    return root


def test_check_for_update_falls_back_to_web_when_api_rate_limited(tmp_path: Path, monkeypatch):
    root = _project_with_version(tmp_path)

    def fail_api(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com/", 403, "rate limit", {}, None)

    monkeypatch.setattr(updater_core, "_http_get_json", fail_api)
    monkeypatch.setattr(updater_core, "github_repo", lambda: "Tomorrowday/Standard-Scanlate")
    monkeypatch.setattr(
        updater_core.urllib.request,
        "urlopen",
        lambda request, timeout=0: _FakeRedirectResponse(
            "https://github.com/Tomorrowday/Standard-Scanlate/releases/tag/v9.9.9"
        ),
    )

    info = check_for_update(root, force=True)

    assert info["error"] is None
    assert info["latest_version"] == "9.9.9"
    assert info["tag"] == "v9.9.9"
    assert info["update_available"] is True
    assert (
        info["asset"]["browser_download_url"]
        == "https://github.com/Tomorrowday/Standard-Scanlate/releases/download/v9.9.9/Standard-Scanlate-v9.9.9.zip"
    )
    assert (
        info["checksum_asset"]["browser_download_url"]
        == "https://github.com/Tomorrowday/Standard-Scanlate/releases/download/v9.9.9/Standard-Scanlate-v9.9.9.zip.sha256"
    )
    assert (root / "data" / "updates" / "check_cache.json").is_file()


def test_check_for_update_reports_error_when_all_sources_fail(tmp_path: Path, monkeypatch):
    root = _project_with_version(tmp_path)

    def fail_api(*args, **kwargs):
        raise urllib.error.HTTPError("https://api.github.com/", 403, "rate limit", {}, None)

    def fail_web(*args, **kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(updater_core, "_http_get_json", fail_api)
    monkeypatch.setattr(updater_core, "github_repo", lambda: "Tomorrowday/Standard-Scanlate")
    monkeypatch.setattr(updater_core.urllib.request, "urlopen", fail_web)

    info = check_for_update(root, force=True)

    assert info["update_available"] is False
    assert info["error"] is not None
    assert "ограничил" in info["error"]


def test_auto_update_prints_check_error(tmp_path: Path, monkeypatch, capsys):
    root = _project_with_version(tmp_path)
    monkeypatch.delenv("MANGA_UPDATE_CHECK", raising=False)
    monkeypatch.setattr(updater_core, "is_git_checkout", lambda _root=None: False)
    monkeypatch.setattr(
        updater_core,
        "check_for_update",
        lambda *args, **kwargs: {
            "error": "GitHub временно ограничил запросы, попробуйте позже",
            "update_available": False,
        },
    )

    result = auto_update(root)

    captured = capsys.readouterr()
    assert "ограничил" in result["message"]
    assert "ограничил" in captured.err


def test_backup_sqlite_db_copies_data(tmp_path: Path):
    source = tmp_path / "scanlate.db"
    connection = sqlite3.connect(source)
    try:
        connection.execute("CREATE TABLE t (value TEXT)")
        connection.execute("INSERT INTO t VALUES ('keep')")
        connection.commit()
    finally:
        connection.close()

    backup = backup_sqlite_db(source, tmp_path / "backup" / "scanlate.db")
    assert backup is not None and backup.is_file()
    check = sqlite3.connect(backup)
    try:
        assert check.execute("SELECT value FROM t").fetchone()[0] == "keep"
    finally:
        check.close()


def test_apply_pending_update_replaces_code_and_preserves_user_data(tmp_path: Path):
    root = tmp_path / "project"
    (root / "src" / "scanlate").mkdir(parents=True)
    (root / "src" / "scanlate" / "__init__.py").write_text('__version__ = "0.1.0"\n', encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (root / "data").mkdir()
    (root / "models").mkdir()
    (root / "models" / "user.bin").write_bytes(b"model")
    (root / "data" / "keep.txt").write_text("user data", encoding="utf-8")
    (root / "fonts").mkdir()
    (root / "fonts" / "user.ttf").write_bytes(b"font")
    (root / "tools" / "uv").mkdir(parents=True)
    (root / "tools" / "uv" / "uv.exe").write_bytes(b"uv")
    (root / ".env").write_text("SECRET=1", encoding="utf-8")
    (root / "start.bat").write_text("old launcher", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "run_scanlate.bat").write_text("old run", encoding="utf-8")
    db_path = root / "data" / "scanlate.db"
    connection = sqlite3.connect(db_path)
    try:
        connection.execute("CREATE TABLE t (value TEXT)")
        connection.execute("INSERT INTO t VALUES ('before-update')")
        connection.commit()
    finally:
        connection.close()

    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("src/scanlate/__init__.py", '__version__ = "0.2.0"\n')
        zf.writestr("src/scanlate/new_module.py", "NEW = True\n")
        zf.writestr("start.bat", "new launcher")
        zf.writestr("scripts/run_scanlate.bat", "new run")
        # Эти файлы не должны перезаписываться, даже если попали в архив.
        zf.writestr("data/keep.txt", "overwritten")
        zf.writestr("models/user.bin", b"overwritten")
        zf.writestr("fonts/user.ttf", b"overwritten")
        zf.writestr("tools/uv/uv.exe", b"overwritten")
        zf.writestr(".env", "SECRET=0")
        zf.writestr("../outside.txt", "bad")

    pending = {
        "version": "0.2.0",
        "from_version": "0.1.0",
        "archive_path": str(archive),
        "sha256": "",
    }
    (root / "data").mkdir(exist_ok=True)

    summary = apply_pending_update(root, pending=pending)
    assert summary["version"] == "0.2.0"
    assert (root / "src" / "scanlate" / "__init__.py").read_text(encoding="utf-8") == '__version__ = "0.2.0"\n'
    assert (root / "src" / "scanlate" / "new_module.py").is_file()
    assert (root / "start.bat").read_text(encoding="utf-8") == "old launcher"
    assert (root / "scripts" / "run_scanlate.bat").read_text(encoding="utf-8") == "new run"
    assert (root / "data" / "keep.txt").read_text(encoding="utf-8") == "user data"
    assert (root / "models" / "user.bin").read_bytes() == b"model"
    assert (root / "fonts" / "user.ttf").read_bytes() == b"font"
    assert (root / "tools" / "uv" / "uv.exe").read_bytes() == b"uv"
    assert (root / ".env").read_text(encoding="utf-8") == "SECRET=1"
    assert not (tmp_path / "outside.txt").exists()
    assert Path(summary["db_backup"]).is_file()
    db_check = sqlite3.connect(db_path)
    try:
        assert db_check.execute("SELECT value FROM t").fetchone()[0] == "before-update"
    finally:
        db_check.close()


def test_pending_update_roundtrip(tmp_path: Path):
    updates = tmp_path / "data" / "updates"
    updates.mkdir(parents=True)
    (updates / "pending.json").write_text(
        json.dumps({"version": "0.2.0", "archive_path": str(tmp_path / "a.zip")}),
        encoding="utf-8",
    )
    pending = get_pending(tmp_path)
    assert pending is not None
    assert pending["version"] == "0.2.0"


def test_system_api_endpoints(client, monkeypatch, tmp_path: Path):
    info = client.get("/api/system/info")
    assert info.status_code == 200, info.text
    payload = info.json()
    assert payload["app_version"]
    assert payload["models_dir"].endswith("models")
    assert "device" in payload and "selected_device" in payload["device"]

    models = client.get("/api/system/models")
    assert models.status_code == 200, models.text
    ids = {item["id"] for item in models.json()["models"]}
    assert {"detect-bubble-v3.3", "anime-manga-big-lama", "manga-ocr-base"} <= ids

    import scanlate.system_api as system_api

    fake_update = {
        "current_version": "0.1.0",
        "latest_version": "0.2.0",
        "update_available": True,
        "mode": "archive",
        "pending": None,
    }
    monkeypatch.setattr(system_api, "check_for_update", lambda *args, **kwargs: dict(fake_update))
    response = client.get("/api/system/update")
    assert response.status_code == 200
    assert response.json()["latest_version"] == "0.2.0"

    monkeypatch.setattr(
        system_api,
        "download_and_stage_update",
        lambda *args, **kwargs: {"version": "0.2.0"},
    )
    download = client.post("/api/system/update/download")
    assert download.status_code == 200
    assert download.json()["ok"] is True
