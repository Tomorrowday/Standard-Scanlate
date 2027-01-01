"""Ленивые обработчики страниц: тяжёлые ML/cv2-модули импортируются только при вызове."""
from __future__ import annotations

import importlib
from typing import Any

_MAP = {
    "cleanup_other_pages_clean_backups": "common",
    "serve_image_file_safely": "common",
    "preload_all_models_endpoint": "vram",
    "release_vram_endpoint": "vram",
    "unload_all_models_endpoint": "vram",
    "get_page_details": "page_details",
    "get_page_speakers": "page_speakers",
    "get_page_image": "page_images",
    "get_page_clean_image": "page_images",
    "get_page_blocks": "page_blocks",
    "save_page_blocks_endpoint": "page_blocks",
    "detect_page_bubbles_by_id": "detect_bubbles",
    "clean_page_bubbles": "clean_page",
    "revert_page_clean": "clean_page",
    "undo_last_clean_step": "clean_page",
    "spot_clean_page": "spot_clean",
    "brush_clean_page": "brush_clean",
    "brush_unet_mask_page": "brush_unet_mask",
    "save_translated_page": "translated_export",
    "open_translated_folder": "translated_export",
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
