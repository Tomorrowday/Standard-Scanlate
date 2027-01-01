import json
import math

from scanlate.translator.database import db_session, get_db
from scanlate.translator.schemas import UpdateTitleSettingsRequest
from scanlate.translator.config import (
    DEFAULT_OCR_MODEL,
    get_available_detectors,
    get_available_cleaners,
    get_available_ocr_models,
    get_available_brush_models,
)
from scanlate.translator.logger import logger
from scanlate.translator.services.page_service_ops.active_settings import invalidate_global_settings_cache
from scanlate.translator.services.page_service_ops.free_text_reshape import clamp_free_text_aspect_ratio
from scanlate.translator.services.clean_history import (
    DEFAULT_CLEAN_UNDO_STEPS,
    normalize_clean_undo_steps,
    trim_clean_histories_to_limit,
)

STROKE_WIDTH_DEFAULT = 2.0
STROKE_WIDTH_MIN = 0.5
STROKE_WIDTH_MAX = 10.0
LINE_HEIGHT_DEFAULT = 1.15
LINE_HEIGHT_MIN = 0.8
LINE_HEIGHT_MAX = 2.0
TEXT_ANTIALIASING_DEFAULT = "crisp"
VALID_TEXT_ANTIALIASING_MODES = {"none", "sharp", "crisp", "strong", "smooth"}
HANGING_PUNCTUATION_MAX_CHARS_DEFAULT = 1
HANGING_PUNCTUATION_MAX_CHARS_MIN = 1
HANGING_PUNCTUATION_MAX_CHARS_MAX = 10
DEFAULT_TEXT_ALIGN = "center"
VALID_TEXT_ALIGNS = {"left", "center", "right"}
VALID_KERNING_MODES = {"optical", "metric"}
DEFAULT_KERNING_MODE = "optical"
KERNING_METRIC_BELOW_DEFAULT = 10
KERNING_METRIC_BELOW_MIN = 0
KERNING_METRIC_BELOW_MAX = 60
DEFAULT_FIXED_FONT_SIZE = 14


def _normalize_text_align(value) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in VALID_TEXT_ALIGNS else DEFAULT_TEXT_ALIGN


def _normalize_kerning_mode(value) -> str:
    mode = str(value or "").strip().lower()
    return mode if mode in VALID_KERNING_MODES else DEFAULT_KERNING_MODE


def _normalize_kerning_metric_below(value) -> dict[str, int]:
    """Нормализует JSON-карту порогов «метрический ниже кегля» по шрифтам."""
    raw = value
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            raw = json.loads(text)
        except (TypeError, ValueError):
            return {}
    if not isinstance(raw, dict):
        return {}
    result: dict[str, int] = {}
    for key, item in raw.items():
        font_id = str(key or "").strip()
        if not font_id:
            continue
        try:
            number = float(item)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(number):
            continue
        result[font_id] = max(
            KERNING_METRIC_BELOW_MIN,
            min(KERNING_METRIC_BELOW_MAX, int(round(number))),
        )
    return result


def _normalize_fixed_font_size(value) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return DEFAULT_FIXED_FONT_SIZE
    return max(8, min(60, number))


def _normalize_padding_mode(value) -> str:
    return {
        "tight": "tight",
        "fit": "tight",
        "loose": "loose",
        "auto": "auto",
        "safe": "auto",
    }.get(str(value or ""), "auto")


def _normalize_bubble_padding(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 4.0
    number = max(0.0, min(45.0, number))
    return round(number * 2.0) / 2.0


def _normalize_stroke_width(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return STROKE_WIDTH_DEFAULT
    return round(min(STROKE_WIDTH_MAX, max(STROKE_WIDTH_MIN, number)), 2)


def _normalize_line_height(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return LINE_HEIGHT_DEFAULT
    if number <= 0:
        return LINE_HEIGHT_DEFAULT
    return round(min(LINE_HEIGHT_MAX, max(LINE_HEIGHT_MIN, number)), 2)


def _normalize_text_antialiasing(value) -> str:
    mode = str(value or "").strip().lower()
    if mode in VALID_TEXT_ANTIALIASING_MODES:
        return mode
    return TEXT_ANTIALIASING_DEFAULT


def _normalize_hanging_punctuation_max_chars(value) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return HANGING_PUNCTUATION_MAX_CHARS_DEFAULT
    return max(
        HANGING_PUNCTUATION_MAX_CHARS_MIN,
        min(HANGING_PUNCTUATION_MAX_CHARS_MAX, number),
    )


def get_global_settings_endpoint():
    """Получить глобальные настройки приложения."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM global_settings WHERE id = 1")
        row = cursor.fetchone()

    settings = dict(row) if row else {
        "detector_model": "v3.3.pt",
        "ocr_model": DEFAULT_OCR_MODEL,
        "clean_model": "anime-manga-big-lama.pt",
        "detect_conf": 0.25,
        "auto_oval_bubble": 1,
        "default_padding": "auto",
        "bubble_padding_x": 8.0,
        "bubble_padding_y": 8.0,
        "default_hyphenation": 1,
        "hanging_punctuation": 1,
        "hanging_punctuation_max_chars": HANGING_PUNCTUATION_MAX_CHARS_DEFAULT,
        "default_text_align": DEFAULT_TEXT_ALIGN,
        "kerning_mode": DEFAULT_KERNING_MODE,
        "kerning_metric_below": "{}",
        "auto_font_size": 1,
        "fixed_font_size": DEFAULT_FIXED_FONT_SIZE,
        "default_stroke": 0,
        "stroke_width": STROKE_WIDTH_DEFAULT,
        "line_height": LINE_HEIGHT_DEFAULT,
        "text_antialiasing": TEXT_ANTIALIASING_DEFAULT,
        "font_bubble": "v_CCFaceFront",
        "font_thought": "v_CCFaceFront",
        "font_free_text": "v_CCFaceFront",
        "font_sfx": "v_Mighty Zeo 2.0",
        "lama_downscale": 0,
        "show_sfx": 0,
        "dict_nlp_mode": "auto",
        "export_format": "png",
        "brush_model": "opencv",
        "brush_threshold": 0.5,
        "brush_extra_dilate": 0,
        "brush_max_side": 512,
        "auto_reshape_free_text": 0,
        "free_text_aspect_ratio": 1.5,
        "auto_angle_bubble": 0,
        "auto_angle_thought": 0,
        "auto_angle_free_text": 0,
        "auto_angle_sfx": 0,
        "clean_lama_bubble": 0,
        "clean_lama_thought": 0,
        "clean_lama_free_text": 1,
        "clean_lama_sfx": 1,
        "clean_undo_steps": DEFAULT_CLEAN_UNDO_STEPS,
    }

    settings["auto_oval_bubble"] = bool(settings.get("auto_oval_bubble", 1))
    settings["default_padding"] = _normalize_padding_mode(settings.get("default_padding"))
    settings["bubble_padding_x"] = _normalize_bubble_padding(settings.get("bubble_padding_x"))
    settings["bubble_padding_y"] = _normalize_bubble_padding(settings.get("bubble_padding_y"))
    settings["default_hyphenation"] = bool(settings.get("default_hyphenation", 1))
    hanging_raw = settings.get("hanging_punctuation")
    settings["hanging_punctuation"] = True if hanging_raw is None else bool(hanging_raw)
    settings["hanging_punctuation_max_chars"] = _normalize_hanging_punctuation_max_chars(
        settings.get("hanging_punctuation_max_chars")
        if settings.get("hanging_punctuation_max_chars") is not None
        else HANGING_PUNCTUATION_MAX_CHARS_DEFAULT
    )
    settings["default_text_align"] = _normalize_text_align(settings.get("default_text_align"))
    settings["kerning_mode"] = _normalize_kerning_mode(settings.get("kerning_mode"))
    settings["kerning_metric_below"] = _normalize_kerning_metric_below(
        settings.get("kerning_metric_below")
    )
    raw_auto_font = settings.get("auto_font_size")
    settings["auto_font_size"] = True if raw_auto_font is None else bool(raw_auto_font)
    settings["fixed_font_size"] = _normalize_fixed_font_size(
        settings.get("fixed_font_size", DEFAULT_FIXED_FONT_SIZE)
    )
    settings["default_stroke"] = bool(settings.get("default_stroke", 0))
    settings["stroke_width"] = _normalize_stroke_width(
        settings.get("stroke_width", STROKE_WIDTH_DEFAULT)
    )
    settings["line_height"] = _normalize_line_height(
        settings.get("line_height", LINE_HEIGHT_DEFAULT)
    )
    settings["text_antialiasing"] = _normalize_text_antialiasing(
        settings.get("text_antialiasing", TEXT_ANTIALIASING_DEFAULT)
    )
    settings["lama_downscale"] = bool(settings.get("lama_downscale", 0))
    settings["show_sfx"] = bool(row["show_sfx"]) if (row and "show_sfx" in row.keys()) else False
    settings["dict_nlp_mode"] = (row["dict_nlp_mode"] if (row and "dict_nlp_mode" in row.keys() and row["dict_nlp_mode"]) else "auto")
    settings["ocr_model"] = (row["ocr_model"] if (row and "ocr_model" in row.keys() and row["ocr_model"]) else DEFAULT_OCR_MODEL)
    settings["export_format"] = (
        row["export_format"]
        if (row and "export_format" in row.keys() and row["export_format"] in ("png", "webp", "avif"))
        else "png"
    )
    available_detectors = get_available_detectors()
    settings["available_detectors"] = available_detectors
    detector_current = settings.get("detector_model")
    if detector_current not in available_detectors and available_detectors:
        # Сохранённая модель могла быть удалена/не скачана — не ломаем настройки.
        settings["detector_model"] = next(iter(available_detectors))
    available_ocr = get_available_ocr_models()
    settings["available_ocr_models"] = available_ocr
    if settings.get("ocr_model") not in available_ocr and available_ocr:
        settings["ocr_model"] = (
            DEFAULT_OCR_MODEL if DEFAULT_OCR_MODEL in available_ocr else next(iter(available_ocr))
        )
    settings["available_cleaners"] = get_available_cleaners()

    available_brush = get_available_brush_models()
    settings["available_brush_models"] = available_brush
    brush_current = settings.get("brush_model")
    settings["brush_model"] = brush_current if brush_current in available_brush else "opencv"
    try:
        settings["brush_threshold"] = float(settings.get("brush_threshold", 0.5) or 0.5)
    except (TypeError, ValueError):
        settings["brush_threshold"] = 0.5
    try:
        settings["brush_extra_dilate"] = int(settings.get("brush_extra_dilate", 0) or 0)
    except (TypeError, ValueError):
        settings["brush_extra_dilate"] = 0
    try:
        settings["brush_max_side"] = int(settings.get("brush_max_side", 512) or 512)
    except (TypeError, ValueError):
        settings["brush_max_side"] = 512
    settings["auto_reshape_free_text"] = bool(settings.get("auto_reshape_free_text", 0))
    settings["free_text_aspect_ratio"] = round(
        clamp_free_text_aspect_ratio(settings.get("free_text_aspect_ratio", 1.5)), 2
    )
    settings["auto_angle_bubble"] = bool(settings.get("auto_angle_bubble", 0))
    settings["auto_angle_thought"] = bool(settings.get("auto_angle_thought", 0))
    settings["auto_angle_free_text"] = bool(settings.get("auto_angle_free_text", 0))
    settings["auto_angle_sfx"] = bool(settings.get("auto_angle_sfx", 0))
    settings["clean_lama_bubble"] = bool(settings.get("clean_lama_bubble", 0))
    settings["clean_lama_thought"] = bool(settings.get("clean_lama_thought", 0))
    settings["clean_lama_free_text"] = bool(settings.get("clean_lama_free_text", 1))
    settings["clean_lama_sfx"] = bool(settings.get("clean_lama_sfx", 1))
    settings["clean_undo_steps"] = normalize_clean_undo_steps(
        settings.get("clean_undo_steps", DEFAULT_CLEAN_UNDO_STEPS)
    )

    return {"success": True, "settings": settings}


def update_global_settings_endpoint(req: UpdateTitleSettingsRequest):
    """Обновить глобальные настройки приложения (частичное обновление: None = оставить текущее)."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM global_settings WHERE id = 1")
        row = cursor.fetchone()

    current = dict(row) if row else {}

    detector_req = req.detector_model.strip() if req.detector_model else None
    ocr_req = req.ocr_model.strip() if req.ocr_model else None
    cleaner_req = req.clean_model.strip() if req.clean_model else None
    if cleaner_req == "simple_lama":
        cleaner_req = "anime-manga-big-lama.pt"

    detector = detector_req if detector_req is not None else (current.get("detector_model") or "v3.3.pt")
    ocr_model_val = ocr_req if ocr_req is not None else (current.get("ocr_model") or DEFAULT_OCR_MODEL)
    cleaner = cleaner_req if cleaner_req is not None else (current.get("clean_model") or "anime-manga-big-lama.pt")
    if cleaner == "simple_lama":
        cleaner = "anime-manga-big-lama.pt"

    conf = float(req.detect_conf) if req.detect_conf is not None else float(current.get("detect_conf") or 0.25)

    if req.auto_oval_bubble is not None:
        auto_oval = 1 if req.auto_oval_bubble else 0
    else:
        auto_oval = int(current.get("auto_oval_bubble") or 0)

    padding = _normalize_padding_mode(
        req.default_padding if req.default_padding is not None else current.get("default_padding")
    )
    bubble_padding_x_val = _normalize_bubble_padding(
        req.bubble_padding_x
        if req.bubble_padding_x is not None
        else current.get("bubble_padding_x", 8.0)
    )
    bubble_padding_y_val = _normalize_bubble_padding(
        req.bubble_padding_y
        if req.bubble_padding_y is not None
        else current.get("bubble_padding_y", 8.0)
    )

    if req.default_hyphenation is not None:
        hyph = 1 if req.default_hyphenation else 0
    else:
        hyph = int(current.get("default_hyphenation") or 0)

    if req.hanging_punctuation is not None:
        hanging_punctuation_val = 1 if req.hanging_punctuation else 0
    else:
        raw_hanging = current.get("hanging_punctuation")
        hanging_punctuation_val = int(raw_hanging) if raw_hanging is not None else 1

    if req.hanging_punctuation_max_chars is not None:
        hanging_punctuation_max_chars_val = _normalize_hanging_punctuation_max_chars(
            req.hanging_punctuation_max_chars
        )
    else:
        hanging_punctuation_max_chars_val = _normalize_hanging_punctuation_max_chars(
            current.get(
                "hanging_punctuation_max_chars",
                HANGING_PUNCTUATION_MAX_CHARS_DEFAULT,
            )
        )

    default_text_align_val = _normalize_text_align(
        req.default_text_align
        if req.default_text_align is not None
        else current.get("default_text_align", DEFAULT_TEXT_ALIGN)
    )
    kerning_mode_val = _normalize_kerning_mode(
        req.kerning_mode
        if req.kerning_mode is not None
        else current.get("kerning_mode", DEFAULT_KERNING_MODE)
    )
    kerning_metric_below_val = _normalize_kerning_metric_below(
        req.kerning_metric_below
        if req.kerning_metric_below is not None
        else current.get("kerning_metric_below")
    )
    if req.auto_font_size is not None:
        auto_font_size_val = 1 if req.auto_font_size else 0
    else:
        raw_auto_font = current.get("auto_font_size")
        auto_font_size_val = int(raw_auto_font) if raw_auto_font is not None else 1
    fixed_font_size_val = _normalize_fixed_font_size(
        req.fixed_font_size
        if req.fixed_font_size is not None
        else current.get("fixed_font_size", DEFAULT_FIXED_FONT_SIZE)
    )

    if req.default_stroke is not None:
        default_stroke_val = 1 if req.default_stroke else 0
    else:
        default_stroke_val = int(current.get("default_stroke") or 0)

    if req.stroke_width is not None:
        stroke_width_val = _normalize_stroke_width(req.stroke_width)
    else:
        stroke_width_val = _normalize_stroke_width(
            current.get("stroke_width", STROKE_WIDTH_DEFAULT)
        )

    if req.line_height is not None:
        line_height_val = _normalize_line_height(req.line_height)
    else:
        line_height_val = _normalize_line_height(
            current.get("line_height", LINE_HEIGHT_DEFAULT)
        )

    if req.text_antialiasing is not None:
        text_antialiasing_val = _normalize_text_antialiasing(req.text_antialiasing)
    else:
        text_antialiasing_val = _normalize_text_antialiasing(
            current.get("text_antialiasing", TEXT_ANTIALIASING_DEFAULT)
        )

    font_b = req.font_bubble if req.font_bubble is not None else (current.get("font_bubble") or "v_CCFaceFront")
    font_t = req.font_thought if req.font_thought is not None else (current.get("font_thought") or "v_CCFaceFront")
    font_f = req.font_free_text if req.font_free_text is not None else (current.get("font_free_text") or "v_CCFaceFront")
    font_s = req.font_sfx if req.font_sfx is not None else (current.get("font_sfx") or "v_Mighty Zeo 2.0")

    if req.lama_downscale is not None:
        downscale = 1 if req.lama_downscale else 0
    else:
        downscale = int(current.get("lama_downscale") or 0)

    if req.show_sfx is not None:
        show_sfx_val = 1 if req.show_sfx else 0
    else:
        show_sfx_val = int(current.get("show_sfx") or 0)

    valid_nlp_modes = {"auto", "sudachi", "electra", "bert_large"}
    if req.dict_nlp_mode in valid_nlp_modes:
        nlp_mode_val = req.dict_nlp_mode
    elif current.get("dict_nlp_mode") in valid_nlp_modes:
        nlp_mode_val = current["dict_nlp_mode"]
    else:
        nlp_mode_val = "auto"

    valid_export_formats = {"png", "webp", "avif"}
    req_export_format = (req.export_format or "").strip().lower()
    if req_export_format in valid_export_formats:
        export_format_val = req_export_format
    elif current.get("export_format") in valid_export_formats:
        export_format_val = current["export_format"]
    else:
        export_format_val = "png"

    available_brush = get_available_brush_models()
    req_brush_model = (req.brush_model or "").strip()
    if req_brush_model in available_brush:
        brush_model_val = req_brush_model
    elif current.get("brush_model") in available_brush:
        brush_model_val = current["brush_model"]
    else:
        brush_model_val = "opencv"

    if req.brush_threshold is not None:
        brush_threshold_val = min(0.9, max(0.1, float(req.brush_threshold)))
    else:
        brush_threshold_val = min(0.9, max(0.1, float(current.get("brush_threshold") or 0.5)))

    if req.brush_extra_dilate is not None:
        brush_extra_dilate_val = min(16, max(-8, int(req.brush_extra_dilate)))
    else:
        brush_extra_dilate_val = min(16, max(-8, int(current.get("brush_extra_dilate") or 0)))

    if req.brush_max_side is not None:
        raw_max_side = int(req.brush_max_side)
    else:
        raw_max_side = int(current.get("brush_max_side") or 512)
    brush_max_side_val = max(128, min(2048, int(round(raw_max_side / 32.0)) * 32))

    if req.auto_reshape_free_text is not None:
        auto_reshape_val = 1 if req.auto_reshape_free_text else 0
    else:
        auto_reshape_val = int(current.get("auto_reshape_free_text") or 0)

    if req.free_text_aspect_ratio is not None:
        free_text_ratio_val = round(clamp_free_text_aspect_ratio(req.free_text_aspect_ratio), 2)
    else:
        free_text_ratio_val = round(
            clamp_free_text_aspect_ratio(current.get("free_text_aspect_ratio", 1.5)), 2
        )

    if req.auto_angle_bubble is not None:
        auto_angle_bubble_val = 1 if req.auto_angle_bubble else 0
    else:
        auto_angle_bubble_val = int(current.get("auto_angle_bubble") or 0)

    if req.auto_angle_thought is not None:
        auto_angle_thought_val = 1 if req.auto_angle_thought else 0
    else:
        auto_angle_thought_val = int(current.get("auto_angle_thought") or 0)

    if req.auto_angle_free_text is not None:
        auto_angle_free_text_val = 1 if req.auto_angle_free_text else 0
    else:
        auto_angle_free_text_val = int(current.get("auto_angle_free_text") or 0)

    if req.auto_angle_sfx is not None:
        auto_angle_sfx_val = 1 if req.auto_angle_sfx else 0
    else:
        auto_angle_sfx_val = int(current.get("auto_angle_sfx") or 0)

    if req.clean_lama_bubble is not None:
        clean_lama_bubble_val = 1 if req.clean_lama_bubble else 0
    else:
        raw = current.get("clean_lama_bubble")
        clean_lama_bubble_val = int(raw) if raw is not None else 0

    if req.clean_lama_thought is not None:
        clean_lama_thought_val = 1 if req.clean_lama_thought else 0
    else:
        raw = current.get("clean_lama_thought")
        clean_lama_thought_val = int(raw) if raw is not None else 0

    if req.clean_lama_free_text is not None:
        clean_lama_free_text_val = 1 if req.clean_lama_free_text else 0
    else:
        raw = current.get("clean_lama_free_text")
        clean_lama_free_text_val = int(raw) if raw is not None else 1

    if req.clean_lama_sfx is not None:
        clean_lama_sfx_val = 1 if req.clean_lama_sfx else 0
    else:
        raw = current.get("clean_lama_sfx")
        clean_lama_sfx_val = int(raw) if raw is not None else 1

    clean_undo_steps_val = normalize_clean_undo_steps(
        req.clean_undo_steps
        if req.clean_undo_steps is not None
        else current.get("clean_undo_steps", DEFAULT_CLEAN_UNDO_STEPS)
    )

    with db_session() as cur:
        cur.execute(
            """
            INSERT INTO global_settings (
                id, detector_model, ocr_model, clean_model, detect_conf,
                auto_oval_bubble, default_padding, bubble_padding_x, bubble_padding_y, default_hyphenation,
                hanging_punctuation, hanging_punctuation_max_chars,
                default_text_align, kerning_mode, kerning_metric_below, auto_font_size, fixed_font_size,
                font_bubble, font_thought, font_free_text, font_sfx, lama_downscale, show_sfx, dict_nlp_mode,
                export_format, brush_model, brush_threshold, brush_extra_dilate, brush_max_side, default_stroke,
                stroke_width, line_height, text_antialiasing, auto_reshape_free_text, free_text_aspect_ratio,
                auto_angle_bubble, auto_angle_thought, auto_angle_free_text, auto_angle_sfx,
                clean_lama_bubble, clean_lama_thought, clean_lama_free_text, clean_lama_sfx,
                clean_undo_steps
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                detector_model = excluded.detector_model,
                ocr_model = excluded.ocr_model,
                clean_model = excluded.clean_model,
                detect_conf = excluded.detect_conf,
                auto_oval_bubble = excluded.auto_oval_bubble,
                default_padding = excluded.default_padding,
                bubble_padding_x = excluded.bubble_padding_x,
                bubble_padding_y = excluded.bubble_padding_y,
                default_hyphenation = excluded.default_hyphenation,
                hanging_punctuation = excluded.hanging_punctuation,
                hanging_punctuation_max_chars = excluded.hanging_punctuation_max_chars,
                default_text_align = excluded.default_text_align,
                kerning_mode = excluded.kerning_mode,
                kerning_metric_below = excluded.kerning_metric_below,
                auto_font_size = excluded.auto_font_size,
                fixed_font_size = excluded.fixed_font_size,
                font_bubble = excluded.font_bubble,
                font_thought = excluded.font_thought,
                font_free_text = excluded.font_free_text,
                font_sfx = excluded.font_sfx,
                lama_downscale = excluded.lama_downscale,
                show_sfx = excluded.show_sfx,
                dict_nlp_mode = excluded.dict_nlp_mode,
                export_format = excluded.export_format,
                brush_model = excluded.brush_model,
                brush_threshold = excluded.brush_threshold,
                brush_extra_dilate = excluded.brush_extra_dilate,
                brush_max_side = excluded.brush_max_side,
                default_stroke = excluded.default_stroke,
                stroke_width = excluded.stroke_width,
                line_height = excluded.line_height,
                text_antialiasing = excluded.text_antialiasing,
                auto_reshape_free_text = excluded.auto_reshape_free_text,
                free_text_aspect_ratio = excluded.free_text_aspect_ratio,
                auto_angle_bubble = excluded.auto_angle_bubble,
                auto_angle_thought = excluded.auto_angle_thought,
                auto_angle_free_text = excluded.auto_angle_free_text,
                auto_angle_sfx = excluded.auto_angle_sfx,
                clean_lama_bubble = excluded.clean_lama_bubble,
                clean_lama_thought = excluded.clean_lama_thought,
                clean_lama_free_text = excluded.clean_lama_free_text,
                clean_lama_sfx = excluded.clean_lama_sfx,
                clean_undo_steps = excluded.clean_undo_steps
            """,
            (detector, ocr_model_val, cleaner, conf, auto_oval, padding, bubble_padding_x_val, bubble_padding_y_val, hyph, hanging_punctuation_val, hanging_punctuation_max_chars_val, default_text_align_val, kerning_mode_val, json.dumps(kerning_metric_below_val, ensure_ascii=False), auto_font_size_val, fixed_font_size_val, font_b, font_t, font_f, font_s, downscale, show_sfx_val, nlp_mode_val, export_format_val, brush_model_val, brush_threshold_val, brush_extra_dilate_val, brush_max_side_val, default_stroke_val, stroke_width_val, line_height_val, text_antialiasing_val, auto_reshape_val, free_text_ratio_val, auto_angle_bubble_val, auto_angle_thought_val, auto_angle_free_text_val, auto_angle_sfx_val, clean_lama_bubble_val, clean_lama_thought_val, clean_lama_free_text_val, clean_lama_sfx_val, clean_undo_steps_val)
        )

        cur.execute("SELECT show_sfx FROM global_settings WHERE id = 1")
        row_sfx = cur.fetchone()
        actual_show_sfx = bool(row_sfx["show_sfx"]) if (row_sfx and "show_sfx" in row_sfx.keys()) else False

    # Настройки изменились — следующий читатель обязан увидеть новые значения.
    invalidate_global_settings_cache()
    trim_clean_histories_to_limit(clean_undo_steps_val)

    logger.info(f"Глобальные настройки обновлены: сжатие={bool(downscale)}, show_sfx={actual_show_sfx}.")
    return {
        "success": True,
        "settings": {
            "detector_model": detector,
            "ocr_model": ocr_model_val,
            "clean_model": cleaner,
            "detect_conf": conf,
            "auto_oval_bubble": bool(auto_oval),
            "default_padding": padding,
            "bubble_padding_x": bubble_padding_x_val,
            "bubble_padding_y": bubble_padding_y_val,
            "default_hyphenation": bool(hyph),
            "hanging_punctuation": bool(hanging_punctuation_val),
            "hanging_punctuation_max_chars": hanging_punctuation_max_chars_val,
            "default_text_align": default_text_align_val,
            "kerning_mode": kerning_mode_val,
            "kerning_metric_below": kerning_metric_below_val,
            "auto_font_size": bool(auto_font_size_val),
            "fixed_font_size": fixed_font_size_val,
            "default_stroke": bool(default_stroke_val),
            "stroke_width": stroke_width_val,
            "line_height": line_height_val,
            "text_antialiasing": text_antialiasing_val,
            "font_bubble": font_b,
            "font_thought": font_t,
            "font_free_text": font_f,
            "font_sfx": font_s,
            "lama_downscale": bool(downscale),
            "show_sfx": actual_show_sfx,
            "dict_nlp_mode": nlp_mode_val,
            "export_format": export_format_val,
            "brush_model": brush_model_val,
            "brush_threshold": brush_threshold_val,
            "brush_extra_dilate": brush_extra_dilate_val,
            "brush_max_side": brush_max_side_val,
            "auto_reshape_free_text": bool(auto_reshape_val),
            "free_text_aspect_ratio": free_text_ratio_val,
            "auto_angle_bubble": bool(auto_angle_bubble_val),
            "auto_angle_thought": bool(auto_angle_thought_val),
            "auto_angle_free_text": bool(auto_angle_free_text_val),
            "auto_angle_sfx": bool(auto_angle_sfx_val),
            "clean_lama_bubble": bool(clean_lama_bubble_val),
            "clean_lama_thought": bool(clean_lama_thought_val),
            "clean_lama_free_text": bool(clean_lama_free_text_val),
            "clean_lama_sfx": bool(clean_lama_sfx_val),
            "clean_undo_steps": clean_undo_steps_val,
        }
    }


def get_available_detectors_endpoint():
    return {"success": True, "detectors": get_available_detectors()}


def get_available_cleaners_endpoint():
    return {"success": True, "cleaners": get_available_cleaners()}


def get_available_ocr_models_endpoint():
    return {"success": True, "ocr_models": get_available_ocr_models()}


def get_available_brush_models_endpoint():
    return {"success": True, "brush_models": get_available_brush_models()}
