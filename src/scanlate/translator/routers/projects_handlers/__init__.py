from scanlate.translator.routers.projects_handlers.global_settings import (
    get_global_settings_endpoint,
    update_global_settings_endpoint,
    get_available_detectors_endpoint,
    get_available_cleaners_endpoint,
    get_available_ocr_models_endpoint,
    get_available_brush_models_endpoint,
)
from scanlate.translator.routers.projects_handlers.scanner import (
    VALID_IMAGE_EXTENSIONS,
    EXCLUDED_DIR_NAMES,
    _scan_and_insert_chapters,
    scan_project,
    rescan_project,
    add_chapters_to_title,
)
from scanlate.translator.routers.projects_handlers.project_crud import (
    get_projects,
    get_project_tree,
    delete_project,
)
from scanlate.translator.routers.projects_handlers.title_settings import (
    update_title_settings,
    get_title_speakers,
)
from scanlate.translator.routers.projects_handlers.glossary import (
    get_glossary,
    add_glossary_item,
    update_glossary_item,
    delete_glossary_item,
)
from scanlate.translator.routers.projects_handlers.characters import (
    get_characters,
    add_character,
    update_character,
    delete_character,
)
from scanlate.translator.routers.projects_handlers.reference import (
    get_reference,
    add_reference_entry,
    update_reference_entry,
    delete_reference_entry,
)
from scanlate.translator.routers.projects_handlers.detailed_stats import (
    get_all_detailed_stats,
    recalculate_title_stats,
)

__all__ = [
    "get_global_settings_endpoint",
    "update_global_settings_endpoint",
    "get_available_detectors_endpoint",
    "get_available_cleaners_endpoint",
    "get_available_ocr_models_endpoint",
    "get_available_brush_models_endpoint",
    "VALID_IMAGE_EXTENSIONS",
    "EXCLUDED_DIR_NAMES",
    "_scan_and_insert_chapters",
    "scan_project",
    "rescan_project",
    "add_chapters_to_title",
    "get_projects",
    "get_project_tree",
    "delete_project",
    "update_title_settings",
    "get_title_speakers",
    "get_glossary",
    "add_glossary_item",
    "update_glossary_item",
    "delete_glossary_item",
    "get_characters",
    "add_character",
    "update_character",
    "delete_character",
    "get_reference",
    "add_reference_entry",
    "update_reference_entry",
    "delete_reference_entry",
    "get_all_detailed_stats",
    "recalculate_title_stats",
]
