from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from scanlate.main import _TranslatorUIStaticFiles


def test_translator_ui_index_is_not_cached_and_hashed_assets_are_immutable(tmp_path: Path):
    (tmp_path / "_next" / "static" / "chunks").mkdir(parents=True)
    (tmp_path / "index.html").write_text("<html></html>", encoding="utf-8")
    (tmp_path / "_next" / "static" / "chunks" / "app.js").write_text("x", encoding="utf-8")

    app = FastAPI()
    app.mount(
        "/translator-ui",
        _TranslatorUIStaticFiles(directory=str(tmp_path), html=True),
        name="translator-ui",
    )
    client = TestClient(app)

    index = client.get("/translator-ui/")
    assert index.status_code == 200
    assert "no-store" in index.headers["cache-control"]

    chunk = client.get("/translator-ui/_next/static/chunks/app.js")
    assert chunk.status_code == 200
    assert "immutable" in chunk.headers["cache-control"]

    missing = client.get("/translator-ui/_next/static/chunks/missing.js")
    assert missing.status_code == 404
    assert "cache-control" not in missing.headers
