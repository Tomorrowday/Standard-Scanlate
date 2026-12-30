import json

import pytest

from scanlate.translator.services.chapter_service_ops.export_payloads import (
    build_chapter_export_payloads,
)
from scanlate.translator.services.sfx_dictionary import (
    lookup_sfx_entries,
    lookup_sfx_hints,
    normalize_kana,
    sfx_db_path,
    sfx_query_variants,
    split_translations,
)

pytestmark = pytest.mark.unit


def test_sfx_sqlite_database_exists_and_loads():
    assert sfx_db_path().is_file()
    assert len(lookup_sfx_entries("バ")) >= 3


def test_sfx_lookup_matches_katakana_and_hiragana_with_normalization():
    matches = lookup_sfx_hints("バ")
    assert len(matches) >= 3
    assert matches[0]["suggestions"][:3] == ["Бам", "бац", "хрясть"]
    assert matches[0]["exact"] == "Быстрый удар"

    hiragana_matches = lookup_sfx_hints("ば!!")
    assert [m["row"] for m in hiragana_matches] == [m["row"] for m in matches]

    no_space = lookup_sfx_hints(normalize_kana("アタ フタ"))
    assert any("Мах" in m["suggestions"] for m in no_space)


def test_sfx_lookup_empty_and_unknown():
    assert lookup_sfx_hints("") == []
    assert lookup_sfx_hints("　") == []


def test_sfx_lookup_handles_trailing_small_tsu_and_repetitions():
    # В таблице «н» записан как ン/ん, а в OCR приходит «ンッ» с хвостовой っ.
    for query in ("ンッ", "んっ", "ンッ!", "ンーッ"):
        matches = lookup_sfx_hints(query)
        assert len(matches) == 1
        assert matches[0]["reading_katakana"] == "ン"
        assert matches[0]["exact"] == "Сдавленный стон, напряжение"

    # «びゅるっ» должно находить точное ビュル, а не только частичное ビュ.
    byuru = lookup_sfx_hints("びゅるっ")
    assert byuru[0]["reading_katakana"] == "ビュル"

    # Повторы усилительных знаков схлопываются: ゴゴゴッ -> ゴ.
    go = lookup_sfx_hints("ゴゴゴッ")
    assert go and go[0]["reading_katakana"] == "ゴ"

    assert "ん" in sfx_query_variants("ンッ!")


def test_split_translations_keeps_paren_commas():
    assert split_translations("Бам, бац, бах") == ("Бам", "бац", "бах")
    assert split_translations("(А, Б), В") == ("(А, Б)", "В")


def test_export_includes_sfx_hints_for_sfx_blocks(make_title, make_chapter, make_page, insert_block):
    title_id = make_title()
    chapter_id = make_chapter(title_id=title_id)
    page_id = make_page(chapter_id, page_number=1)
    insert_block(page_id, "sfx-block", class_id=3, order_index=1, jap_text="バ")
    insert_block(page_id, "bubble-block", class_id=0, order_index=2, jap_text="バ")

    _context_json, dialogues_json, *_ = build_chapter_export_payloads(chapter_id)
    dialogues = json.loads(dialogues_json)

    sfx = next(d for d in dialogues if d["type"] == "sfx")
    bubble = next(d for d in dialogues if d["type"] == "bubble")
    assert sfx["sfx_hints"][0]["variants"][:3] == ["Бам", "бац", "хрясть"]
    assert sfx["sfx_hints"][0]["exact"] == "Быстрый удар"
    assert "sfx_hints" not in bubble
