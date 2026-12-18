from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.api


def test_rename_series_folder_via_api(client):
    series = client.post(
        "/api/series",
        json={
            "title_original": "テスト作品",
            "source_url": "https://example.com/rename-test",
            "platform": "other",
        },
    ).json()
    root = client.app.state.config.library_root.resolve()
    old_name = "テスト作品"
    new_name = "Новое название"
    old_dir = root / "series" / old_name
    old_dir.mkdir(parents=True)
    (old_dir / "series.json").write_text(
        json.dumps({"uid": series["uid"], "name": old_name}, ensure_ascii=False),
        encoding="utf-8",
    )

    response = client.patch(f"/api/series/{series['id']}", json={"title_ru": new_name})
    assert response.status_code == 200, response.text

    new_dir = root / "series" / new_name
    assert new_dir.is_dir()
    assert not old_dir.exists()
    sidecar = json.loads((new_dir / "series.json").read_text(encoding="utf-8"))
    assert sidecar["slug"] == new_name
    assert sidecar["title_ru"] == new_name
    assert response.json()["title_ru"] == new_name
