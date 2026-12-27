from fastapi import HTTPException
import scanlate.translator.services.chapter_service as chapter_service
from scanlate.translator.logger import logger


def apply_chapter_hyphenation(chapter_id: int, min_hyphens: bool):
    try:
        updated_count = chapter_service.apply_hyphenation_to_chapter_service(
            chapter_id, min_hyphens
        )
        return {"success": True, "updated_count": updated_count}
    except Exception as e:
        logger.error(f"Ошибка применения переносов к главе {chapter_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
