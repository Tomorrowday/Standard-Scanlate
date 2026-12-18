from __future__ import annotations

from types import SimpleNamespace

import pytest

from scanlate.tracker import frontend_build
from scanlate.tracker.frontend_build import rebuild_frontends

pytestmark = pytest.mark.api


def _prepare_projects(base_dir):
    for relative in (frontend_build.BUILD_TARGETS[0][1], frontend_build.BUILD_TARGETS[1][1]):
        project = base_dir / relative
        project.mkdir(parents=True, exist_ok=True)
        (project / "package.json").write_text("{}", encoding="utf-8")


def test_frontend_rebuild_endpoint(tmp_path, monkeypatch, client):
    _prepare_projects(tmp_path)
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs["cwd"]))
        return SimpleNamespace(returncode=0, stdout="built", stderr="")

    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(frontend_build.subprocess, "run", fake_run)

    response = client.post("/api/frontend/rebuild")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["ok"] is True
    assert [item["id"] for item in payload["targets"]] == ["web", "translator"]
    assert all(item["ok"] and item["output_tail"] == "built" for item in payload["targets"])
    assert len(calls) == 2


def test_frontend_rebuild_reports_failure(tmp_path, monkeypatch, client):
    _prepare_projects(tmp_path)
    monkeypatch.setattr(frontend_build.shutil, "which", lambda name: "npm")
    monkeypatch.setattr(
        frontend_build.subprocess,
        "run",
        lambda cmd, **kwargs: SimpleNamespace(returncode=1, stdout="", stderr="TS error"),
    )

    payload = client.post("/api/frontend/rebuild").json()
    assert payload["ok"] is False
    assert all("TS error" in item["output_tail"] for item in payload["targets"])


def test_frontend_rebuild_rejects_concurrent_run(tmp_path, monkeypatch):
    assert frontend_build._build_lock.acquire(blocking=False)
    try:
        with pytest.raises(Exception) as exc_info:
            rebuild_frontends(tmp_path)
        assert getattr(exc_info.value, "status_code", None) == 409
    finally:
        frontend_build._build_lock.release()
