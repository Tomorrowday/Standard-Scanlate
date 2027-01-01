# tests/unit/test_database_and_settings.py
# Быстрые тесты инициализации БД, безопасных миграций и настроек приложения.

import sqlite3

import pytest
from scanlate.translator import database
from scanlate.translator.schemas import UpdateTitleSettingsRequest
from scanlate.translator.services.page_service_ops.active_settings import (
    get_active_global_settings,
    invalidate_global_settings_cache,
)

pytestmark = pytest.mark.unit


def _table_columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}


def test_init_db_is_idempotent():
    database.init_db()
    database.init_db()

    with database.get_db() as conn:
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        assert {
            "global_settings",
            "translator_titles",
            "translator_chapters",
            "pages",
            "text_blocks",
            "glossary",
            "series",
            "chapters",
        } <= tables
        assert conn.execute("SELECT COUNT(*) FROM global_settings WHERE id = 1").fetchone()[0] == 1


def test_safe_migration_adds_missing_columns(tmp_path, monkeypatch):
    old_db = tmp_path / "old_manga_db.sqlite"
    conn = sqlite3.connect(old_db)
    conn.execute(
        """
        CREATE TABLE global_settings (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            default_font_size INTEGER DEFAULT 14,
            detector_model TEXT DEFAULT 'yolo_manga.pt',
            clean_model TEXT DEFAULT 'anime-manga-big-lama.pt',
            detect_conf REAL DEFAULT 0.25,
            auto_oval_bubble INTEGER DEFAULT 1,
            default_padding TEXT DEFAULT 'safe',
            default_hyphenation INTEGER DEFAULT 1,
            font_bubble TEXT DEFAULT 'v_CCFaceFront',
            font_thought TEXT DEFAULT 'v_CCFaceFront',
            font_sfx TEXT DEFAULT 'v_Mighty Zeo 2.0'
        )
        """
    )
    conn.execute("INSERT INTO global_settings (id, default_font_size) VALUES (1, 14)")
    conn.commit()
    conn.close()

    monkeypatch.setattr(database, "DB_PATH", old_db)
    database.init_db()

    with database.get_db() as conn:
        columns = _table_columns(conn, "global_settings")
    assert {
        "lama_downscale",
        "show_sfx",
        "dict_nlp_mode",
        "ocr_model",
        "export_format",
        "brush_model",
        "brush_threshold",
        "brush_extra_dilate",
        "brush_max_side",
        "clean_lama_bubble",
        "clean_lama_thought",
        "clean_lama_free_text",
        "clean_lama_sfx",
        "clean_undo_steps",
        "stroke_width",
        "line_height",
        "text_antialiasing",
        "hanging_punctuation",
        "hanging_punctuation_max_chars",
        "kerning_metric_below",
        "font_free_text",
    } <= columns


def test_init_db_closes_hung_timer_sessions(make_chapter):
    from scanlate.translator.database import db_session

    chapter_id = make_chapter(chapter_number="1")
    with db_session() as cur:
        cur.execute(
            """
            UPDATE translator_chapters
            SET work_seconds = 5, timer_started_at = 1000, timer_last_seen_at = 1300
            WHERE id = ?
            """,
            (chapter_id,),
        )

    database.init_db()

    with database.get_db() as conn:
        row = conn.execute(
            "SELECT work_seconds, timer_started_at, timer_last_seen_at FROM translator_chapters WHERE id = ?",
            (chapter_id,),
        ).fetchone()
    assert row["work_seconds"] == 305  # 5 + (1300 - 1000): только до последнего heartbeat
    assert row["timer_started_at"] is None
    assert row["timer_last_seen_at"] is None


def test_partial_settings_update_preserves_other_fields_and_invalidates_cache():
    from scanlate.translator.routers.projects_handlers.global_settings import update_global_settings_endpoint

    invalidate_global_settings_cache()
    before = get_active_global_settings()
    assert int(before["default_font_size"]) == 14

    update_global_settings_endpoint(
        UpdateTitleSettingsRequest(font_bubble="Betina Script", detect_conf=0.42)
    )
    after = get_active_global_settings()

    assert after["font_bubble"] == "Betina Script"
    assert float(after["detect_conf"]) == pytest.approx(0.42)
    # Поля, которые не передавались, обязаны сохраниться.
    assert after["font_sfx"] == before["font_sfx"]
    assert after["font_free_text"] == before["font_free_text"]
    assert int(after["default_font_size"]) == int(before["default_font_size"])

    # Точечное обновление не должно сбрасывать ранее изменённые поля.
    update_global_settings_endpoint(
        UpdateTitleSettingsRequest(font_thought="v_Augie", font_free_text="Betina Script")
    )
    final = get_active_global_settings()
    assert final["font_bubble"] == "Betina Script"
    assert final["font_thought"] == "v_Augie"
    assert final["font_free_text"] == "Betina Script"
    assert final["font_sfx"] == before["font_sfx"]
    assert float(final["detect_conf"]) == pytest.approx(0.42)


def test_brush_settings_are_clamped_and_max_side_is_multiple_of_32():
    from scanlate.translator.routers.projects_handlers.global_settings import update_global_settings_endpoint

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(
            brush_threshold=5.0,
            brush_extra_dilate=999,
            brush_max_side=500,
        )
    )
    settings = res["settings"]
    assert settings["brush_threshold"] == pytest.approx(0.9)
    assert settings["brush_extra_dilate"] == 16
    assert settings["brush_max_side"] == 512
    assert settings["brush_max_side"] % 32 == 0

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(
            brush_threshold=-3.0,
            brush_extra_dilate=-999,
            brush_max_side=10,
        )
    )
    settings = res["settings"]
    assert settings["brush_threshold"] == pytest.approx(0.1)
    assert settings["brush_extra_dilate"] == -8
    assert settings["brush_max_side"] == 128


def test_smart_clean_class_method_defaults_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["clean_lama_bubble"] is False
    assert defaults["clean_lama_thought"] is False
    assert defaults["clean_lama_free_text"] is True
    assert defaults["clean_lama_sfx"] is True

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(clean_lama_bubble=True, clean_lama_sfx=False)
    )
    settings = res["settings"]
    assert settings["clean_lama_bubble"] is True
    assert settings["clean_lama_thought"] is False
    assert settings["clean_lama_free_text"] is True
    assert settings["clean_lama_sfx"] is False

    # Частичное обновление другого поля не должно сбрасывать тогглы клина.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    final = get_active_global_settings()
    assert bool(final["clean_lama_bubble"]) is True
    assert bool(final["clean_lama_thought"]) is False
    assert bool(final["clean_lama_free_text"]) is True
    assert bool(final["clean_lama_sfx"]) is False


def test_stroke_width_default_clamp_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["stroke_width"] == pytest.approx(2.0)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(stroke_width=99))
    assert res["settings"]["stroke_width"] == pytest.approx(10.0)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(stroke_width=-5))
    assert res["settings"]["stroke_width"] == pytest.approx(0.5)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(stroke_width=3.25))
    assert res["settings"]["stroke_width"] == pytest.approx(3.25)

    # Частичное обновление другого поля сохраняет толщину обводки.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    assert get_active_global_settings()["stroke_width"] == pytest.approx(3.25)


def test_hanging_punctuation_defaults_clamp_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["hanging_punctuation"] is True
    assert defaults["hanging_punctuation_max_chars"] == 1

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(
            hanging_punctuation=False,
            hanging_punctuation_max_chars=99,
        )
    )
    assert res["settings"]["hanging_punctuation"] is False
    assert res["settings"]["hanging_punctuation_max_chars"] == 10

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(hanging_punctuation_max_chars=-5)
    )
    assert res["settings"]["hanging_punctuation_max_chars"] == 1
    assert res["settings"]["hanging_punctuation"] is False

    # Частичное обновление другого поля сохраняет тоггл и лимит.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    final = get_active_global_settings()
    assert bool(final["hanging_punctuation"]) is False
    assert int(final["hanging_punctuation_max_chars"]) == 1


def test_line_height_default_clamp_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["line_height"] == pytest.approx(1.15)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(line_height=1.5))
    assert res["settings"]["line_height"] == pytest.approx(1.5)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(line_height=99))
    assert res["settings"]["line_height"] == pytest.approx(2.0)

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(line_height=1.333))
    assert res["settings"]["line_height"] == pytest.approx(1.33)

    # Частичное обновление другого поля сохраняет интервал.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    assert get_active_global_settings()["line_height"] == pytest.approx(1.33)


def test_text_antialiasing_default_normalize_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["text_antialiasing"] == "crisp"

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(text_antialiasing="smooth")
    )
    assert res["settings"]["text_antialiasing"] == "smooth"

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(text_antialiasing="unknown-mode")
    )
    assert res["settings"]["text_antialiasing"] == "crisp"

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(text_antialiasing="sharp")
    )
    assert res["settings"]["text_antialiasing"] == "sharp"

    # Частичное обновление другого поля сохраняет режим сглаживания.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    final = get_active_global_settings()
    assert final["text_antialiasing"] == "sharp"


def test_clean_undo_steps_setting_is_clamped_and_returned():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["clean_undo_steps"] == 5

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(clean_undo_steps=7))
    assert res["settings"]["clean_undo_steps"] == 7
    assert get_active_global_settings()["clean_undo_steps"] == 7

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(clean_undo_steps=99))
    assert res["settings"]["clean_undo_steps"] == 20

    res = update_global_settings_endpoint(UpdateTitleSettingsRequest(clean_undo_steps=-3))
    assert res["settings"]["clean_undo_steps"] == 0
    assert get_global_settings_endpoint()["settings"]["clean_undo_steps"] == 0


def test_kerning_metric_below_defaults_clamp_and_partial_update():
    from scanlate.translator.routers.projects_handlers.global_settings import (
        get_global_settings_endpoint,
        update_global_settings_endpoint,
    )

    invalidate_global_settings_cache()
    defaults = get_global_settings_endpoint()["settings"]
    assert defaults["kerning_metric_below"] == {}

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(
            kerning_metric_below={
                "v_CCFaceFront": 14,
                "Betina Script": 0,
                "v_Augie": 999,
                "bad": "nope",
            }
        )
    )
    assert res["settings"]["kerning_metric_below"] == {
        "v_CCFaceFront": 14,
        "Betina Script": 0,
        "v_Augie": 60,
    }

    # Частичное обновление других полей не должно затирать карту порогов.
    update_global_settings_endpoint(UpdateTitleSettingsRequest(font_bubble="Betina Script"))
    final = get_active_global_settings()
    assert final["kerning_metric_below"] == '{"v_CCFaceFront": 14, "Betina Script": 0, "v_Augie": 60}'
    assert get_global_settings_endpoint()["settings"]["kerning_metric_below"] == {
        "v_CCFaceFront": 14,
        "Betina Script": 0,
        "v_Augie": 60,
    }

    res = update_global_settings_endpoint(
        UpdateTitleSettingsRequest(kerning_metric_below={})
    )
    assert res["settings"]["kerning_metric_below"] == {}


def test_get_active_global_settings_reads_database_and_caches():
    invalidate_global_settings_cache()
    first = get_active_global_settings()
    second = get_active_global_settings()
    assert first == second
    assert first["export_format"] == "png"

    # Кэш возвращает копию: порча словаря не влияет на следующие чтения.
    first["export_format"] = "avif"
    assert get_active_global_settings()["export_format"] == "png"
