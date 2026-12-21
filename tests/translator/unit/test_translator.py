# tests/unit/test_translator.py
# Разбор ответов LLM и санитизация перевода.

import pytest
from scanlate.translator.services import translator

pytestmark = pytest.mark.unit


# --- _parse_numbered_blocks -------------------------------------------------------


def test_parse_numbered_blocks_basic_and_multiline():
    raw = "[1] Первая реплика\nпродолжение\n[2] Вторая"
    parsed = translator._parse_numbered_blocks(raw)
    assert parsed == {0: "Первая реплика\nпродолжение", 1: "Вторая"}


def test_parse_numbered_blocks_strips_think_blocks():
    raw = (
        "<think>черновик [1] не должен попасть</think>\n"
        "[1] Финальный ответ\n"
        "[2] Ещё реплика"
    )
    parsed = translator._parse_numbered_blocks(raw)
    assert parsed == {0: "Финальный ответ", 1: "Ещё реплика"}


def test_parse_numbered_blocks_strips_unclosed_think():
    raw = "[1] Готово\n<think>оборванные размышления [2] мусор"
    parsed = translator._parse_numbered_blocks(raw)
    assert parsed == {0: "Готово"}


def test_parse_numbered_blocks_supports_markdown_and_colon():
    raw = "**[1]** Жирный маркер\n[2]: С двоеточием\n```json\n[3] Игнор кода?"
    parsed = translator._parse_numbered_blocks(raw)
    assert parsed[0] == "Жирный маркер"
    assert parsed[1] == "С двоеточием"


def test_parse_numbered_blocks_keeps_unknown_prefix_as_text():
    raw = "Вступление без маркера\n[1] Реплика"
    parsed = translator._parse_numbered_blocks(raw)
    assert parsed == {0: "Реплика"}


# --- sanitize_translation / _strip_wrapping_quotes --------------------------------


def test_sanitize_strips_block_type_and_speaker_prefixes():
    assert translator.sanitize_translation("(bubble): Привет") == "Привет"
    assert translator.sanitize_translation("[Дэндзи]: Привет") == "Привет"
    assert translator.sanitize_translation("(thought) Мысли") == "Мысли"


def test_strip_wrapping_quotes_only_for_whole_phrase():
    assert translator._strip_wrapping_quotes("«Привет»") == "Привет"
    assert translator._strip_wrapping_quotes('"Привет"') == "Привет"
    # Две разные цитаты в одной реплике не должны терять кавычки.
    assert translator._strip_wrapping_quotes("«Раз» и «два»") == "«Раз» и «два»"
    assert translator._strip_wrapping_quotes('"Раз" и "два"') == '"Раз" и "два"'


def test_sanitize_does_not_strip_quote_of_whole_phrase_with_inner_quotes():
    assert translator.sanitize_translation("«Он сказал «да»»") == "Он сказал «да»"
