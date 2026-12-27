# tests/unit/test_prompts.py
# Редактируемый файл промпта для LLM: создание из шаблона, сохранение правок, экспорт.

import json

import pytest

from scanlate.translator.services.chapter_service_ops.export_payloads import (
    build_chapter_export_payloads,
)
from scanlate.translator.services.prompts import (
    CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS,
    editable_prompt_path,
    ensure_editable_prompt,
    get_export_instructions,
)

pytestmark = pytest.mark.unit


def test_editable_prompt_is_created_from_bundled_default_and_preserves_edits():
    path = editable_prompt_path()
    assert not path.exists()

    first = get_export_instructions()
    assert path.is_file()
    assert first == CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS
    assert path.read_text(encoding="utf-8").strip() == CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS

    custom = "Мой собственный промпт для перевода."
    path.write_text(custom, encoding="utf-8-sig")

    assert ensure_editable_prompt() == path
    assert path.read_text(encoding="utf-8-sig") == custom
    assert get_export_instructions() == custom


def test_empty_prompt_file_falls_back_to_bundled_default():
    path = ensure_editable_prompt()
    path.write_text("   \n", encoding="utf-8")

    assert get_export_instructions() == CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS


def test_chapter_export_uses_edited_prompt_file(make_title, make_chapter, tmp_path):
    path = ensure_editable_prompt()
    custom = "Переведи реплики и верни JSON."
    path.write_text(custom, encoding="utf-8")

    title_id = make_title(folder_path=str(tmp_path))
    chapter_id = make_chapter(title_id=title_id, chapter_number="1", folder_path=str(tmp_path))
    context_json, _dialogues_json, _ctx_name, _dlg_name, _folder = build_chapter_export_payloads(
        chapter_id
    )

    assert json.loads(context_json)["instructions"] == custom
