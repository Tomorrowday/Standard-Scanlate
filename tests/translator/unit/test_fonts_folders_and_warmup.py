# tests/unit/test_fonts_folders_and_warmup.py
# Реестр шрифтов fonts/, открытие папки raw главы и прогрев моделей.

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scanlate.translator.main import app
from scanlate.translator.services.fonts import get_font_path, list_fonts
from scanlate.translator.services.prompts import CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS
from scanlate.translator.routers.chapters_handlers import open_folder
from scanlate.translator.routers.pages_handlers import vram

pytestmark = pytest.mark.unit


def _touch(path: Path, content: bytes = b"font") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)


def test_list_fonts_keeps_legacy_ids_and_adds_custom_fonts(tmp_path):
    _touch(tmp_path / "v_CCFaceFront-Regular_v1.28.ttf")
    _touch(tmp_path / "My Custom Font.otf")
    _touch(tmp_path / "readme.txt")

    fonts = list_fonts(tmp_path)

    assert [f["id"] for f in fonts] == ["v_CCFaceFront", "My Custom Font"]
    assert fonts[0]["filename"] == "v_CCFaceFront-Regular_v1.28.ttf"
    assert fonts[0]["label"] == "v_CCFaceFront (Основной)"


def test_get_font_path_rejects_traversal_and_unsupported_files(tmp_path):
    _touch(tmp_path / "ok.ttf")
    _touch(tmp_path / "note.txt")

    assert get_font_path("ok.ttf", tmp_path) == (tmp_path / "ok.ttf").resolve()
    for bad in ("../ok.ttf", "sub/ok.ttf", "note.txt", ""):
        with pytest.raises(ValueError):
            get_font_path(bad, tmp_path)
    with pytest.raises(FileNotFoundError):
        get_font_path("missing.ttf", tmp_path)


def test_fonts_api_lists_and_serves_files(tmp_path, monkeypatch):
    from scanlate.translator import config as translator_config

    _touch(tmp_path / "v_CCFaceFront-Regular_v1.28.ttf")
    monkeypatch.setattr(translator_config, "FONTS_DIR", tmp_path)
    tc = TestClient(app)

    listed = tc.get("/api/fonts")
    assert listed.status_code == 200
    payload = listed.json()
    assert payload["success"] is True
    assert any(item["id"] == "v_CCFaceFront" for item in payload["fonts"])

    served = tc.get("/api/fonts/v_CCFaceFront-Regular_v1.28.ttf")
    assert served.status_code == 200
    assert served.headers["content-type"].startswith("font/ttf")
    assert tc.get("/api/fonts/unknown.ttf").status_code == 404


def test_fonts_api_empty_dir_does_not_fail(tmp_path, monkeypatch):
    from scanlate.translator import config as translator_config

    monkeypatch.setattr(translator_config, "FONTS_DIR", tmp_path)
    tc = TestClient(app)
    listed = tc.get("/api/fonts")
    assert listed.status_code == 200
    assert listed.json() == {"success": True, "fonts": []}


def test_open_chapter_raw_folder_opens_raw_dir(make_title, make_chapter, tmp_path, monkeypatch):
    chapter_dir = tmp_path / "Chapter 1"
    raw_dir = chapter_dir / "raw"
    raw_dir.mkdir(parents=True)
    title_id = make_title(folder_path=str(tmp_path))
    chapter_id = make_chapter(title_id=title_id, chapter_number="1", folder_path=str(chapter_dir))

    opened: list[Path] = []
    monkeypatch.setattr(open_folder, "_open_folder_in_explorer", lambda target: opened.append(Path(target)))

    res = open_folder.open_chapter_raw_folder(chapter_id)

    assert res["success"] is True
    assert Path(res["path"]) == raw_dir
    assert opened == [raw_dir]


def test_preload_models_endpoint_calls_ml_preload(monkeypatch, client=None):
    tc = client or TestClient(app)
    called: list[dict] = []

    def fake_preload(cfg):
        called.append(dict(cfg))
        return {
            "vram_before_mb": 1.0,
            "vram_after_mb": 2.0,
            "loaded": ["detector", "ocr", "cleaner", "dictionary"],
            "errors": {},
        }

    monkeypatch.setattr(vram.ml, "preload_all", fake_preload)

    res = tc.post("/api/pages/preload-models")

    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["loaded"] == ["detector", "ocr", "cleaner", "dictionary"]
    assert called and called[0]["ocr_model"] == "hayai-ocr-v2.7-supernova"


def test_prompt_requires_sentence_ending_punctuation():
    prompt = CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS.lower()
    assert "точк" in prompt
    assert "знак конца предложения" in prompt
