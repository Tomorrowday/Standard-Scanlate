# services/page_service_ops/__init__.py
# Ленивый фасад операций страницы: тяжёлые ML/cv2-модули не грузятся при импорте пакета.
from __future__ import annotations

import importlib
from typing import Any

_MAP = {
    "get_active_global_settings": "active_settings",
    "save_page_blocks_service": "save_blocks",
    "detect_page_bubbles_service": "detect_page",
    "clean_page_bubbles_service": "clean_page",
    "revert_page_clean_service": "clean_page",
    "backfill_page_original_font_sizes": "font_size_measure",
}


def __getattr__(name: str) -> Any:
    module_name = _MAP.get(name)
    if module_name is None:
        raise AttributeError(name)
    module = importlib.import_module(f"{__name__}.{module_name}")
    value = getattr(module, name)
    globals()[name] = value
    return value


__all__ = list(_MAP)
