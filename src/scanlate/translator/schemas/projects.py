# schemas/projects.py
from pydantic import BaseModel
from typing import Any, Optional


class ScanProjectRequest(BaseModel):
    name: str
    folder_path: str


class AddChapterRequest(BaseModel):
    folder_path: str
    chapter_number: Optional[str] = ""


class UpdateTitleSettingsRequest(BaseModel):
    description: Optional[str] = None
    default_font_size: Optional[int] = None
    auto_font_scale_with_base: Optional[bool] = None
    detector_model: Optional[str] = None
    ocr_model: Optional[str] = None
    clean_model: Optional[str] = None
    detect_conf: Optional[float] = None
    auto_oval_bubble: Optional[bool] = None
    default_padding: Optional[str] = None
    bubble_padding_x: Optional[float] = None
    bubble_padding_y: Optional[float] = None
    default_hyphenation: Optional[bool] = None
    hanging_punctuation: Optional[bool] = None
    hanging_punctuation_max_chars: Optional[int] = None
    default_text_align: Optional[str] = None
    kerning_mode: Optional[str] = None
    kerning_metric_below: Optional[dict[str, Any]] = None
    auto_font_size: Optional[bool] = None
    fixed_font_size: Optional[int] = None
    default_stroke: Optional[bool] = None
    stroke_width: Optional[float] = None
    line_height: Optional[float] = None
    text_antialiasing: Optional[str] = None
    font_bubble: Optional[str] = None
    font_thought: Optional[str] = None
    font_sfx: Optional[str] = None
    lama_downscale: Optional[bool] = None
    show_sfx: Optional[bool] = None
    dict_nlp_mode: Optional[str] = None
    export_format: Optional[str] = None
    brush_model: Optional[str] = None
    brush_threshold: Optional[float] = None
    brush_extra_dilate: Optional[int] = None
    brush_max_side: Optional[int] = None
    auto_reshape_free_text: Optional[bool] = None
    free_text_aspect_ratio: Optional[float] = None
    auto_angle_bubble: Optional[bool] = None
    auto_angle_thought: Optional[bool] = None
    auto_angle_free_text: Optional[bool] = None
    auto_angle_sfx: Optional[bool] = None
    clean_lama_bubble: Optional[bool] = None
    clean_lama_thought: Optional[bool] = None
    clean_lama_free_text: Optional[bool] = None
    clean_lama_sfx: Optional[bool] = None
    clean_undo_steps: Optional[int] = None


class GlossaryItemCreate(BaseModel):
    jap_word: Optional[str] = ""
    rus_word: str
    context: Optional[str] = ""


class GlossaryItemUpdate(BaseModel):
    """Частичное обновление термина глоссария (инлайн-редактирование)."""

    jap_word: Optional[str] = None
    rus_word: Optional[str] = None
    context: Optional[str] = None


class CharacterCreate(BaseModel):
    name: str
    original_name: Optional[str] = ""
    description: Optional[str] = ""
    role: Optional[str] = ""


class CharacterUpdate(BaseModel):
    """Частичное обновление персонажа тайтла."""

    name: Optional[str] = None
    original_name: Optional[str] = None
    description: Optional[str] = None
    role: Optional[str] = None
