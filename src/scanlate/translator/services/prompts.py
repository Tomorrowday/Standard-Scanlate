"""
Системные инструкции для JSON-экспорта диалогов (Claude / ChatGPT).

Встроенный шаблон лежит рядом в prompt_templates/translation_instructions.txt,
а пользовательская редактируемая копия — в data/prompts/translation_instructions.txt
(путь можно переопределить через MANGA_PROMPTS_DIR). Файл создаётся из шаблона
при первом запуске и не перезаписывается при обновлениях.
"""

from __future__ import annotations

from pathlib import Path

from scanlate.translator import config
from scanlate.translator.logger import logger

PROMPT_FILENAME = "translation_instructions.txt"
_DEFAULT_PROMPT_PATH = (
    Path(__file__).resolve().parent / "prompt_templates" / PROMPT_FILENAME
)


def _read_prompt_file(path: Path) -> str:
    # utf-8-sig: пользователь может сохранить файл через Блокнот с BOM.
    return path.read_text(encoding="utf-8-sig")


def _default_export_instructions() -> str:
    return _read_prompt_file(_DEFAULT_PROMPT_PATH).strip()


# Встроенный базовый текст — используется как fallback и для первичного создания файла.
CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS = _default_export_instructions()


def prompts_dir() -> Path:
    path = Path(config.PROMPTS_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def editable_prompt_path() -> Path:
    return prompts_dir() / PROMPT_FILENAME


def ensure_editable_prompt() -> Path:
    """Создаёт пользовательский файл промпта из базового шаблона, если его ещё нет."""
    path = editable_prompt_path()
    if path.is_file():
        return path

    tmp_path = path.with_name(path.name + ".tmp")
    try:
        tmp_path.write_text(CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS + "\n", encoding="utf-8")
        tmp_path.replace(path)
        logger.info("Создан базовый файл промпта для LLM: %s", path)
    except OSError as exc:
        logger.warning("Не удалось создать файл промпта %s: %s", path, exc)
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
    return path


def get_export_instructions() -> str:
    """Читает актуальный текст промпта из пользовательского файла на каждом экспорте."""
    path = ensure_editable_prompt()
    try:
        text = _read_prompt_file(path).strip()
    except OSError as exc:
        logger.warning("Не удалось прочитать файл промпта %s: %s — использую встроенный", path, exc)
        return CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS
    if not text:
        logger.warning("Файл промпта %s пуст — использую встроенный шаблон", path)
        return CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS
    return text


__all__ = [
    "CLAUDE_CHATGPT_EXPORT_INSTRUCTIONS",
    "PROMPT_FILENAME",
    "editable_prompt_path",
    "ensure_editable_prompt",
    "get_export_instructions",
    "prompts_dir",
]
