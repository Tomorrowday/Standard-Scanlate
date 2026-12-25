from __future__ import annotations

import json
from pathlib import Path

import pytest

from scanlate import __version__
from scanlate import changelog as changelog_mod
from scanlate.changelog import (
    acknowledge_changelog,
    get_changelog_info,
    load_changelog,
    maybe_handle_version_change,
    parse_changelog,
    register_startup,
    schedule_frontend_rebuild,
    version_state_path,
)

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]


def test_parse_changelog_sorts_newest_first_and_joins_continuations():
    text = """# История изменений

## 1.0.0 — 2025-12-01

- Первый релиз
- Пункт с продолжением
  на следующей строке

## 1.2.0 — 2026-01-02

- Новая фича
- Ещё одна
"""
    entries = parse_changelog(text)
    assert [entry["version"] for entry in entries] == ["1.2.0", "1.0.0"]
    assert entries[0]["date"] == "2026-01-02"
    assert entries[0]["changes"] == ["Новая фича", "Ещё одна"]
    assert entries[1]["changes"] == ["Первый релиз", "Пункт с продолжением на следующей строке"]


def test_project_changelog_lists_current_version_first():
    entries = load_changelog(ROOT)
    assert entries
    assert entries[0]["version"] == __version__
    assert entries[0]["changes"]


def test_version_change_detected_shown_and_acknowledged(tmp_path: Path):
    base = tmp_path / "project"
    base.mkdir()
    (base / "CHANGELOG.md").write_text(
        "## 1.0.1 — 2026-01-02\n- Исправление\n\n## 1.0.0 — 2026-01-01\n- Релиз\n",
        encoding="utf-8",
    )
    data = base / "data"

    first = register_startup(base, data, "1.0.0")
    assert first["version_changed"] is False
    assert first["needs_frontend_rebuild"] is False

    second = register_startup(base, data, "1.0.1")
    assert second["version_changed"] is True
    assert second["previous_version"] == "1.0.0"
    assert second["pending"] is True
    assert second["needs_frontend_rebuild"] is True

    info = get_changelog_info(base, data, "1.0.1")
    assert info["updated"] is True
    assert info["previous_version"] == "1.0.0"
    assert [entry["version"] for entry in info["entries"]] == ["1.0.1", "1.0.0"]

    acknowledge_changelog(data)
    assert get_changelog_info(base, data, "1.0.1")["updated"] is False

    # Повторный запуск той же версии не показывает окно снова.
    third = register_startup(base, data, "1.0.1")
    assert third["version_changed"] is False
    assert third["pending"] is False


def test_last_update_fallback_marks_version_as_updated(tmp_path: Path):
    base = tmp_path / "project"
    base.mkdir()
    last_update_dir = base / "data" / "updates"
    last_update_dir.mkdir(parents=True)
    (last_update_dir / "last_update.json").write_text(
        json.dumps({"version": "2.0.0", "from_version": "1.0.0"}),
        encoding="utf-8",
    )
    result = register_startup(base, base / "data", "2.0.0")
    assert result["version_changed"] is True
    assert result["previous_version"] == "1.0.0"
    assert result["pending"] is True
    assert result["needs_frontend_rebuild"] is True


def test_last_update_with_ready_frontend_skips_duplicate_rebuild(tmp_path: Path):
    base = tmp_path / "project"
    base.mkdir()
    last_update_dir = base / "data" / "updates"
    last_update_dir.mkdir(parents=True)
    (last_update_dir / "last_update.json").write_text(
        json.dumps(
            {
                "version": "2.0.0",
                "from_version": "1.0.0",
                "frontend_ready": True,
            }
        ),
        encoding="utf-8",
    )
    result = register_startup(base, base / "data", "2.0.0")
    assert result["version_changed"] is True
    assert result["pending"] is True
    assert result["needs_frontend_rebuild"] is False


def test_version_change_schedules_frontend_rebuild(tmp_path: Path, monkeypatch):
    base = tmp_path / "project"
    base.mkdir()
    data = base / "data"
    register_startup(base, data, "1.0.0")
    calls = []
    monkeypatch.setattr(
        changelog_mod,
        "schedule_frontend_rebuild",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    result = maybe_handle_version_change(base, data, "1.0.1")

    assert result["version_changed"] is True
    assert len(calls) == 1


def test_schedule_frontend_rebuild_records_status(tmp_path: Path, monkeypatch):
    base = tmp_path / "project"
    project = base / "frontend" / "web"
    project.mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    data = base / "data"

    monkeypatch.setattr(changelog_mod, "_find_npm", lambda: "npm")
    monkeypatch.setattr(
        changelog_mod,
        "_run_frontend_rebuild",
        lambda _base: {"ok": True, "targets": [{"id": "web", "ok": True}]},
    )

    status = schedule_frontend_rebuild(base, data, "1.0.1", synchronous=True)
    assert status["status"] == "running"
    info = get_changelog_info(base, data, "1.0.1")
    assert info["frontend_rebuild"]["status"] == "ok"


def test_schedule_frontend_rebuild_failure_is_reported(tmp_path: Path, monkeypatch):
    base = tmp_path / "project"
    project = base / "frontend" / "web"
    project.mkdir(parents=True)
    (project / "package.json").write_text("{}", encoding="utf-8")
    data = base / "data"

    monkeypatch.setattr(changelog_mod, "_find_npm", lambda: "npm")
    monkeypatch.setattr(
        changelog_mod,
        "_run_frontend_rebuild",
        lambda _base: {
            "ok": False,
            "targets": [{"id": "web", "label": "Основной интерфейс", "ok": False, "output_tail": "TS error"}],
        },
    )

    schedule_frontend_rebuild(base, data, "1.0.1", synchronous=True)
    status = get_changelog_info(base, data, "1.0.1")["frontend_rebuild"]
    assert status["status"] == "failed"
    assert "TS error" in status["message"]


def test_changelog_api_reports_and_acknowledges(client, config):
    (config.base_dir / "CHANGELOG.md").write_text(
        f"## {__version__} — 2026-01-02\n- Новая версия\n",
        encoding="utf-8",
    )
    path = version_state_path(config.data_dir)
    state = json.loads(path.read_text(encoding="utf-8"))
    state["pending"] = True
    state["previous_version"] = "0.0.1"
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    response = client.get("/api/system/changelog")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["updated"] is True
    assert payload["current_version"] == __version__
    assert payload["previous_version"] == "0.0.1"
    assert payload["entries"]
    assert payload["entries"][0]["version"] == __version__

    ack = client.post("/api/system/changelog/ack")
    assert ack.status_code == 200, ack.text
    assert client.get("/api/system/changelog").json()["updated"] is False
