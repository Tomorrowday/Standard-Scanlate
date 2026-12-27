# routers/chapters_handlers/sync_files.py
# Сверка страниц главы с файлами raw/clean на диске.

from fastapi import HTTPException

from scanlate.translator.logger import logger
from scanlate.translator.services.library_sync import sync_chapter_pages


def sync_chapter_files(chapter_id: int):
    """Сверяет список страниц главы с диском (удалённые/новые/заменённые файлы)."""
    try:
        result = sync_chapter_pages(chapter_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.error("Ошибка сверки главы %s с диском: %s", chapter_id, e)
        raise HTTPException(status_code=500, detail=f"Не удалось сверить главу с диском: {e}")

    added = int(result.get("added_pages", 0))
    removed = int(result.get("removed_pages", 0))
    updated = int(result.get("updated_pages", 0))
    label = result.get("chapter_number") or chapter_id
    if added or removed or updated:
        message = (
            f"Глава {label}: страницы +{added} / −{removed} / обновлено {updated}"
        )
    else:
        message = f"Глава {label}: всё актуально"
    return {
        "success": True,
        "message": message,
        **result,
    }
