"""SQLAlchemy-модели таблиц переводчика в единой БД `data/scanlate.db`.

Трекер и переводчик теперь живут в одном SQLite-файле:
  * `series` / `chapters` — канонические сущности библиотеки (модели трекера);
  * `translator_titles` / `translator_chapters` — legacy-сущности переводчика,
    сохраняющие старые целочисленные ID для совместимости API и фронтенда;
  * `pages` / `text_blocks` / `glossary` / `global_settings` — данные переводчика.

Связь с каноническими сущностями:
  * `translator_titles.canonical_series_id` -> `series.id` (ON DELETE CASCADE);
  * `translator_chapters.canonical_chapter_id` -> `chapters.id` (ON DELETE CASCADE).
"""
from __future__ import annotations

from sqlalchemy import (
    Column,
    Float,
    ForeignKey,
    Index,
    Integer,
    Text,
    text,
)

from scanlate.tracker.db import Base


class TranslatorTitle(Base):
    __tablename__ = "translator_titles"
    __table_args__ = {"sqlite_autoincrement": True}

    id = Column(Integer, primary_key=True, autoincrement=True)
    canonical_series_id = Column(
        Integer,
        ForeignKey("series.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    name = Column(Text, nullable=False)
    folder_path = Column(Text, nullable=False)
    description = Column(Text, default="")
    default_font_size = Column(Integer, default=14)
    auto_font_scale_with_base = Column(Integer, default=1)
    detector_model = Column(Text, default="v3.3.pt")
    clean_model = Column(Text, default="anime-manga-big-lama.pt")
    detect_conf = Column(Float, default=0.25)
    auto_oval_bubble = Column(Integer, default=1)
    default_padding = Column(Text, default="auto")
    default_hyphenation = Column(Integer, default=1)
    font_bubble = Column(Text, default="v_CCFaceFront")
    font_thought = Column(Text, default="v_CCFaceFront")
    font_sfx = Column(Text, default="v_Mighty Zeo 2.0")
    created_at = Column(Text, server_default=text("CURRENT_TIMESTAMP"))


class TranslatorChapter(Base):
    __tablename__ = "translator_chapters"
    __table_args__ = (
        Index("idx_translator_chapters_title", "title_id"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    canonical_chapter_id = Column(
        Integer,
        ForeignKey("chapters.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    title_id = Column(
        Integer,
        ForeignKey("translator_titles.id", ondelete="CASCADE"),
        nullable=False,
    )
    volume_number = Column(Text, default="1")
    chapter_number = Column(Text, nullable=False)
    folder_path = Column(Text)
    work_seconds = Column(Integer, default=0)
    timer_started_at = Column(Integer)
    timer_last_seen_at = Column(Integer)
    cached_replicas_count = Column(Integer)
    cached_words_count = Column(Integer)


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        Index("idx_pages_chapter", "chapter_id"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    chapter_id = Column(
        Integer,
        ForeignKey("translator_chapters.id", ondelete="CASCADE"),
    )
    page_number = Column(Integer)
    file_path = Column(Text, nullable=False)
    clean_path = Column(Text)
    panels_json = Column(Text, server_default=text("'[]'"))
    status = Column(Text, server_default=text("'raw'"))


class TextBlock(Base):
    __tablename__ = "text_blocks"
    __table_args__ = (
        Index("idx_text_blocks_page", "page_id"),
    )

    id = Column(Text, primary_key=True)
    page_id = Column(Integer, ForeignKey("pages.id", ondelete="CASCADE"))
    class_id = Column(Integer, default=0)
    x = Column(Float)
    y = Column(Float)
    width = Column(Float)
    height = Column(Float)
    rotation = Column(Float, default=0.0)
    jap_text = Column(Text, default="")
    rus_text = Column(Text, default="")
    speaker = Column(Text, default="")
    order_index = Column(Integer, default=0)
    font_size = Column(Integer)
    # Измеренный кегль оригинального текста (em в единицах базовой страницы 1200px).
    original_font_size = Column(Float, nullable=True)
    # Нормированный bbox исходного текста внутри рамки (JSON [x, y, w, h]).
    original_ink_box = Column(Text, nullable=True)
    font_family = Column(Text, default="v_CCFaceFront")
    is_bold = Column(Integer, default=0)
    is_italic = Column(Integer, default=0)
    is_uppercase = Column(Integer, default=0)
    has_stroke = Column(Integer, default=0)
    text_color = Column(Text, default="black")
    # Пользовательский цвет обводки (NULL — авто-контраст к text_color).
    stroke_color = Column(Text, nullable=True)
    shape = Column(Text, default="rect")
    padding_mode = Column(Text, default="auto")
    # Персональные отступы бабла, % от ширины/высоты (NULL — глобальные).
    padding_x = Column(Float, nullable=True)
    padding_y = Column(Float, nullable=True)
    min_hyphens = Column(Integer, default=1)
    # Свешивание знаков препинания для отдельной фразы (0 — выключено).
    hanging_punctuation = Column(Integer, default=1)
    # Выравнивание строк: left | center | right.
    text_align = Column(Text, default="center")
    # Деформация текста (JSON TextWarp: пресет/параметры или сетка 4x4); NULL — без деформации.
    warp = Column(Text, nullable=True)
    status = Column(Text, default="new")


class GlossaryEntry(Base):
    __tablename__ = "glossary"
    __table_args__ = (
        Index("idx_glossary_title", "title_id"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    title_id = Column(
        Integer,
        ForeignKey("translator_titles.id", ondelete="CASCADE"),
        nullable=False,
    )
    jap_word = Column(Text, nullable=False)
    rus_word = Column(Text, nullable=False)
    context = Column(Text, default="")
    # Единый справочник: тип записи (term/character) и поля персонажа.
    entry_type = Column(Text, nullable=False, default="term", server_default=text("'term'"))
    original_name = Column(Text, nullable=False, default="", server_default=text("''"))
    description = Column(Text, nullable=False, default="", server_default=text("''"))
    role = Column(Text, nullable=False, default="", server_default=text("''"))


class Character(Base):
    """Персонаж тайтла: отдельная сущность рядом с глоссарием.

    Привязан к ``translator_titles.id`` (legacy-ID переводчика), как и glossary,
    поэтому доступен из карточки тайтла в трекере и из редактора перевода.
    """

    __tablename__ = "characters"
    __table_args__ = (
        Index("idx_characters_title", "title_id"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    title_id = Column(
        Integer,
        ForeignKey("translator_titles.id", ondelete="CASCADE"),
        nullable=False,
    )
    name = Column(Text, nullable=False)
    original_name = Column(Text, default="")
    description = Column(Text, default="")
    role = Column(Text, default="")


class GlobalSettings(Base):
    __tablename__ = "global_settings"

    id = Column(Integer, primary_key=True)
    default_font_size = Column(Integer, default=14)
    detector_model = Column(Text, default="v3.3.pt")
    clean_model = Column(Text, default="anime-manga-big-lama.pt")
    detect_conf = Column(Float, default=0.25)
    auto_oval_bubble = Column(Integer, default=1)
    default_padding = Column(Text, default="auto")
    bubble_padding_x = Column(Float, default=8.0)
    bubble_padding_y = Column(Float, default=8.0)
    default_hyphenation = Column(Integer, default=1)
    hanging_punctuation = Column(Integer, default=1)
    hanging_punctuation_max_chars = Column(Integer, default=1)
    default_text_align = Column(Text, default="center")
    kerning_mode = Column(Text, default="optical")
    # JSON {"font_id": N}: при оптическом кёрнинге для этого шрифта на кеглях
    # меньше N (в единицах базовой страницы 1200px) используется метрический.
    # Пустой объект/отсутствующий шрифт = порог по умолчанию (10).
    kerning_metric_below = Column(Text, default="{}")
    auto_font_size = Column(Integer, default=1)
    fixed_font_size = Column(Integer, default=14)
    default_stroke = Column(Integer, default=0)
    # Толщина обводки текста в px базовой страницы 1200px.
    stroke_width = Column(Float, default=2.0)
    # Межстрочный интервал (множитель кегля), по умолчанию 1.15.
    line_height = Column(Float, default=1.15)
    # Режим сглаживания краёв текста: none | sharp | crisp | strong | smooth.
    text_antialiasing = Column(Text, default="crisp")
    font_bubble = Column(Text, default="v_CCFaceFront")
    font_thought = Column(Text, default="v_CCFaceFront")
    font_free_text = Column(Text, default="v_CCFaceFront")
    font_sfx = Column(Text, default="v_Mighty Zeo 2.0")
    lama_precision = Column(Text, default="fp32")
    lama_downscale = Column(Integer, default=0)
    show_sfx = Column(Integer, default=0)
    dict_nlp_mode = Column(Text, default="auto")
    ocr_model = Column(Text, default="hayai-ocr-v2.7-supernova")
    export_format = Column(Text, default="png")
    brush_model = Column(Text, default="opencv")
    brush_threshold = Column(Float, default=0.5)
    brush_extra_dilate = Column(Integer, default=0)
    brush_max_side = Column(Integer, default=512)
    auto_reshape_free_text = Column(Integer, default=0)
    free_text_aspect_ratio = Column(Float, default=1.5)
    auto_angle_bubble = Column(Integer, default=0)
    auto_angle_thought = Column(Integer, default=0)
    auto_angle_free_text = Column(Integer, default=0)
    auto_angle_sfx = Column(Integer, default=0)
    clean_lama_bubble = Column(Integer, default=0)
    clean_lama_thought = Column(Integer, default=0)
    clean_lama_free_text = Column(Integer, default=1)
    clean_lama_sfx = Column(Integer, default=1)
    clean_undo_steps = Column(Integer, default=5)
    font_size_metric_version = Column(Integer, default=0)
