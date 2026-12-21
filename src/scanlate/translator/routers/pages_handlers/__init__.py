from scanlate.translator.routers.pages_handlers.common import (
    _get_clean_backup_path,
    _backup_clean_file_if_exists,
    cleanup_other_pages_clean_backups,
    serve_image_file_safely,
)
from scanlate.translator.routers.pages_handlers.vram import (
    preload_all_models_endpoint,
    release_vram_endpoint,
    unload_all_models_endpoint,
)
from scanlate.translator.routers.pages_handlers.page_details import get_page_details
from scanlate.translator.routers.pages_handlers.page_speakers import get_page_speakers
from scanlate.translator.routers.pages_handlers.page_images import get_page_image, get_page_clean_image
from scanlate.translator.routers.pages_handlers.page_blocks import get_page_blocks, save_page_blocks_endpoint
from scanlate.translator.routers.pages_handlers.detect_bubbles import detect_page_bubbles_by_id
from scanlate.translator.routers.pages_handlers.clean_page import (
    clean_page_bubbles,
    revert_page_clean,
    undo_last_clean_step,
)
from scanlate.translator.routers.pages_handlers.spot_clean import spot_clean_page
from scanlate.translator.routers.pages_handlers.brush_clean import brush_clean_page
from scanlate.translator.routers.pages_handlers.translated_export import save_translated_page, open_translated_folder

__all__ = [
    "_get_clean_backup_path",
    "_backup_clean_file_if_exists",
    "cleanup_other_pages_clean_backups",
    "serve_image_file_safely",
    "release_vram_endpoint",
    "preload_all_models_endpoint",
    "unload_all_models_endpoint",
    "get_page_details",
    "get_page_speakers",
    "get_page_image",
    "get_page_clean_image",
    "get_page_blocks",
    "save_page_blocks_endpoint",
    "detect_page_bubbles_by_id",
    "clean_page_bubbles",
    "revert_page_clean",
    "undo_last_clean_step",
    "spot_clean_page",
    "brush_clean_page",
    "save_translated_page",
    "open_translated_folder",
]
