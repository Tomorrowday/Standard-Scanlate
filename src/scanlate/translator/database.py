# database.py
"""
Доступ к единой базе данных Standard Scanlate (SQLite, WAL).

Единая БД: `data/scanlate.db`. Схему создаёт и обновляет Alembic
(`alembic/versions/0004_unified_translator_schema.py`); `init_db()` выполняет
только идемпотентные доводки после миграций:
  * гарантирует наличие строки и колонок `global_settings`;
  * закрывает зависшие сессии таймера глав переводчика.

Таблицы переводчика:
  * `translator_titles` — legacy-ID тайтлов переводчика + `canonical_series_id`;
  * `translator_chapters` — legacy-ID глав переводчика + `canonical_chapter_id`;
  * `pages`, `text_blocks`, `glossary`, `global_settings`.
"""

import sqlite3
from contextlib import contextmanager
from typing import Iterator
from scanlate.translator.config import DB_PATH, ORIGINAL_FONT_SIZE_METRIC_VERSION


def _create_connection() -> sqlite3.Connection:
    """Создаёт соединение с SQLite (WAL, busy-timeout, включённые FK)."""
    conn = sqlite3.connect(DB_PATH, timeout=15.0)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def get_db() -> Iterator[sqlite3.Connection]:
    """Открывает соединение с БД на время работы: коммит при выходе."""
    conn = _create_connection()
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def db_session():
    """Соединение с автоматическим commit при успехе и rollback при ошибке."""
    with get_db() as conn:
        cursor = conn.cursor()
        try:
            yield cursor
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def _table_exists(cursor: sqlite3.Cursor, table: str) -> bool:
    row = cursor.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _table_columns(cursor: sqlite3.Cursor, table: str) -> set[str]:
    return {row[1] for row in cursor.execute(f"PRAGMA table_info({table})").fetchall()}


def init_db():
    """Идемпотентная доводка единой БД после миграций Alembic."""
    with db_session() as cursor:
        if not _table_exists(cursor, "global_settings"):
            # Схему создаёт Alembic; сюда попадаем только на БД без миграций.
            raise RuntimeError(
                "В БД нет таблицы global_settings. Выполните alembic upgrade head "
                "или scripts/merge_databases.py --apply"
            )

        # Идемпотентная доводка колонок единого справочника (после Alembic 0006).
        if _table_exists(cursor, "glossary"):
            gl_cols = _table_columns(cursor, "glossary")
            for col_def in [
                "entry_type TEXT NOT NULL DEFAULT 'term'",
                "original_name TEXT NOT NULL DEFAULT ''",
                "description TEXT NOT NULL DEFAULT ''",
                "role TEXT NOT NULL DEFAULT ''",
            ]:
                if col_def.split()[0] not in gl_cols:
                    cursor.execute(f"ALTER TABLE glossary ADD COLUMN {col_def}")

        # Измеренный кегль оригинала у блока (Auto-размер по скану).
        if _table_exists(cursor, "text_blocks"):
            tb_cols = _table_columns(cursor, "text_blocks")
            if "original_font_size" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN original_font_size REAL")
            if "original_ink_box" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN original_ink_box TEXT")
            if "padding_x" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN padding_x REAL")
            if "padding_y" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN padding_y REAL")
            if "hanging_punctuation" not in tb_cols:
                cursor.execute(
                    "ALTER TABLE text_blocks ADD COLUMN hanging_punctuation INTEGER DEFAULT 1"
                )
            if "stroke_color" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN stroke_color TEXT")
            if "text_align" not in tb_cols:
                cursor.execute(
                    "ALTER TABLE text_blocks ADD COLUMN text_align TEXT DEFAULT 'center'"
                )
            if "warp" not in tb_cols:
                cursor.execute("ALTER TABLE text_blocks ADD COLUMN warp TEXT")

        # Переключатель «масштабировать авто-кегль от базового кегля тайтла».
        if _table_exists(cursor, "translator_titles"):
            tt_cols = _table_columns(cursor, "translator_titles")
            if "auto_font_scale_with_base" not in tt_cols:
                cursor.execute(
                    "ALTER TABLE translator_titles ADD COLUMN auto_font_scale_with_base INTEGER DEFAULT 1"
                )

        existing_cols = _table_columns(cursor, "global_settings")
        for col_def in [
            "lama_downscale INTEGER DEFAULT 0",
            "show_sfx INTEGER DEFAULT 0",
            "dict_nlp_mode TEXT DEFAULT 'auto'",
            "ocr_model TEXT DEFAULT 'hayai-ocr-v2.7-supernova'",
            "export_format TEXT DEFAULT 'png'",
            "brush_model TEXT DEFAULT 'opencv'",
            "brush_threshold REAL DEFAULT 0.5",
            "brush_extra_dilate INTEGER DEFAULT 0",
            "brush_max_side INTEGER DEFAULT 512",
            "hanging_punctuation INTEGER DEFAULT 1",
            "hanging_punctuation_max_chars INTEGER DEFAULT 1",
            "default_text_align TEXT DEFAULT 'center'",
            "kerning_mode TEXT DEFAULT 'optical'",
            "kerning_metric_below TEXT DEFAULT '{}'",
            "auto_font_size INTEGER DEFAULT 1",
            "fixed_font_size INTEGER DEFAULT 14",
            "default_stroke INTEGER DEFAULT 0",
            "stroke_width REAL DEFAULT 2.0",
            "line_height REAL DEFAULT 1.15",
            "text_antialiasing TEXT DEFAULT 'crisp'",
            "auto_reshape_free_text INTEGER DEFAULT 0",
            "free_text_aspect_ratio REAL DEFAULT 1.5",
            "auto_angle_bubble INTEGER DEFAULT 0",
            "auto_angle_thought INTEGER DEFAULT 0",
            "auto_angle_free_text INTEGER DEFAULT 0",
            "auto_angle_sfx INTEGER DEFAULT 0",
            "clean_lama_bubble INTEGER DEFAULT 0",
            "clean_lama_thought INTEGER DEFAULT 0",
            "clean_lama_free_text INTEGER DEFAULT 1",
            "clean_lama_sfx INTEGER DEFAULT 1",
            "clean_undo_steps INTEGER DEFAULT 5",
            "font_size_metric_version INTEGER DEFAULT 0",
            "bubble_padding_x REAL DEFAULT 4.0",
            "bubble_padding_y REAL DEFAULT 4.0",
            "font_free_text TEXT DEFAULT 'v_CCFaceFront'",
        ]:
            col_name = col_def.split()[0]
            if col_name in existing_cols:
                continue
            cursor.execute(f"ALTER TABLE global_settings ADD COLUMN {col_def}")

        cursor.execute("SELECT COUNT(*) FROM global_settings WHERE id = 1")
        if cursor.fetchone()[0] == 0:
            cursor.execute(
                """
                INSERT INTO global_settings (
                    id, default_font_size, detector_model, clean_model, ocr_model, detect_conf,
                    auto_oval_bubble, default_padding, default_hyphenation,
                    hanging_punctuation, hanging_punctuation_max_chars,
                    font_bubble, font_thought, font_free_text, font_sfx, lama_downscale, show_sfx, dict_nlp_mode,
                    export_format, brush_model, brush_threshold, brush_extra_dilate, brush_max_side, default_stroke,
                    stroke_width, text_antialiasing, auto_reshape_free_text, free_text_aspect_ratio,
                    auto_angle_bubble, auto_angle_thought, auto_angle_free_text, auto_angle_sfx,
                    clean_lama_bubble, clean_lama_thought, clean_lama_free_text, clean_lama_sfx
                ) VALUES (1, 14, 'v3.3.pt', 'anime-manga-big-lama.pt', 'hayai-ocr-v2.7-supernova', 0.25, 1, 'auto', 1, 1, 1, 'v_CCFaceFront', 'v_CCFaceFront', 'v_CCFaceFront', 'v_Mighty Zeo 2.0', 0, 0, 'auto', 'png', 'opencv', 0.5, 0, 512, 0, 2.0, 'crisp', 0, 1.5, 0, 0, 0, 0, 0, 0, 1, 1)
                """
            )

        cursor.execute(
            "UPDATE global_settings SET clean_model = 'anime-manga-big-lama.pt' WHERE clean_model = 'simple_lama'"
        )
        cursor.execute(
            "UPDATE global_settings SET line_height = 1.15 WHERE id = 1 AND line_height IS NULL"
        )
        # Старый «запасной» отступ 4% не применялся к измеренным баблам (там был
        # жёсткий 8%). Теперь отступ единый и настраиваемый — переносим дефолт.
        cursor.execute(
            "UPDATE global_settings SET bubble_padding_x = 8.0 WHERE id = 1 AND bubble_padding_x = 4.0"
        )
        cursor.execute(
            "UPDATE global_settings SET bubble_padding_y = 8.0 WHERE id = 1 AND bubble_padding_y = 4.0"
        )
        cursor.execute(
            "UPDATE global_settings SET clean_undo_steps = 5 WHERE id = 1 AND clean_undo_steps IS NULL"
        )
        # Старые два режима отступа заменены тремя: safe → auto, fit → tight.
        cursor.execute(
            "UPDATE global_settings SET default_padding = 'auto' WHERE default_padding = 'safe'"
        )
        cursor.execute(
            "UPDATE global_settings SET default_padding = 'tight' WHERE default_padding = 'fit'"
        )
        if _table_exists(cursor, "text_blocks"):
            cursor.execute(
                "UPDATE text_blocks SET padding_mode = 'auto' WHERE padding_mode = 'safe'"
            )
            cursor.execute(
                "UPDATE text_blocks SET padding_mode = 'tight' WHERE padding_mode = 'fit'"
            )
        # Старый дефолт manga-ocr-base заменяем рекомендуемой базовой Hayai OCR.
        cursor.execute(
            "UPDATE global_settings SET ocr_model = 'hayai-ocr-v2.7-supernova' "
            "WHERE id = 1 AND (ocr_model IS NULL OR TRIM(ocr_model) = '' OR ocr_model = 'manga-ocr-base')"
        )

        # Смена версии алгоритма замера кегля оригинала: сбрасываем старые
        # значения, чтобы они пересчитались по исправленному алгоритму при
        # следующем открытии страницы (ленивый дозамер в get_page_blocks).
        version_row = cursor.execute(
            "SELECT font_size_metric_version FROM global_settings WHERE id = 1"
        ).fetchone()
        metric_version = int(version_row[0]) if version_row and version_row[0] is not None else 0
        if metric_version < ORIGINAL_FONT_SIZE_METRIC_VERSION:
            if _table_exists(cursor, "text_blocks"):
                cursor.execute(
                    "UPDATE text_blocks SET original_font_size = NULL, original_ink_box = NULL"
                )
            cursor.execute(
                "UPDATE global_settings SET font_size_metric_version = ? WHERE id = 1",
                (ORIGINAL_FONT_SIZE_METRIC_VERSION,),
            )

        if _table_exists(cursor, "translator_chapters"):
            # Закрываем сессии таймера, зависшие с прошлого запуска сервера.
            # Засчитываем время только до последнего heartbeat.
            cursor.execute(
                """
                UPDATE translator_chapters
                SET work_seconds = COALESCE(work_seconds, 0)
                        + MAX(0, COALESCE(timer_last_seen_at, timer_started_at) - timer_started_at),
                    timer_started_at = NULL,
                    timer_last_seen_at = NULL
                WHERE timer_started_at IS NOT NULL
                """
            )
            if _table_exists(cursor, "chapters"):
                from scanlate.translator.services.library_canonical import (
                    sync_all_translator_chapter_labels,
                )

                sync_all_translator_chapter_labels(cursor)
