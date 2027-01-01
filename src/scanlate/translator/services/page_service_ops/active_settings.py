# services/page_service_ops/active_settings.py
# Чтение актуальных настроек приложения из таблицы global_settings

import threading
from typing import Any, Dict, Optional
from scanlate.translator.database import get_db

# Настройки читаются на каждый /analyze, /ocr и клин (десятки раз при открытии
# JP-плашек), поэтому держим их в потокобезопасном кэше до записи настроек.
_settings_lock = threading.Lock()
_cached_settings: Optional[Dict[str, Any]] = None

_DEFAULT_SETTINGS: Dict[str, Any] = {
    "detector_model": "v3.3.pt",
    "ocr_model": "hayai-ocr-v2.7-supernova",
    "clean_model": "anime-manga-big-lama.pt",
    "detect_conf": 0.25,
    "auto_oval_bubble": 1,
    "default_padding": "auto",
    "bubble_padding_x": 8.0,
    "bubble_padding_y": 8.0,
    "default_hyphenation": 1,
    "hanging_punctuation": 1,
    "hanging_punctuation_max_chars": 1,
    "default_text_align": "center",
    "kerning_mode": "optical",
    "kerning_metric_below": "{}",
    "auto_font_size": 1,
    "fixed_font_size": 14,
    "default_stroke": 0,
    "stroke_width": 2.0,
    "line_height": 1.15,
    "text_antialiasing": "crisp",
    "font_bubble": "v_CCFaceFront",
    "font_thought": "v_CCFaceFront",
    "font_free_text": "v_CCFaceFront",
    "font_sfx": "v_Mighty Zeo 2.0",
    "lama_downscale": 0,
    "show_sfx": 0,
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
    "clean_undo_steps": 5,
}

# Соответствие класса бабла настройке метода клина в умном режиме.
# True — LaMa (inpainting), False — White (заливка белым).
_CLEAN_LAMA_SETTING_BY_CLASS = {
    0: ("clean_lama_bubble", 0),
    1: ("clean_lama_thought", 0),
    2: ("clean_lama_free_text", 1),
    3: ("clean_lama_sfx", 1),
}


def get_clean_use_lama_by_class(cfg: Dict[str, Any]) -> Dict[int, bool]:
    """Возвращает карту class_id -> использовать ли LaMa в умном клине."""
    return {
        class_id: bool(cfg.get(setting_key, default))
        for class_id, (setting_key, default) in _CLEAN_LAMA_SETTING_BY_CLASS.items()
    }


def invalidate_global_settings_cache() -> None:
    """Сбрасывает кэш настроек после записи (вызывается из update-эндпоинта)."""
    global _cached_settings
    with _settings_lock:
        _cached_settings = None


def get_active_global_settings() -> Dict[str, Any]:
    global _cached_settings

    # Быстрый путь без лока: словарь заменяется атомарно целиком.
    cached = _cached_settings
    if cached is not None:
        return dict(cached)

    with _settings_lock:
        if _cached_settings is not None:
            return dict(_cached_settings)

        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT * FROM global_settings WHERE id = 1")
            row = cur.fetchone()

        settings = dict(row) if row else dict(_DEFAULT_SETTINGS)
        _cached_settings = settings
        return dict(settings)
