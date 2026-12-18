# routers/chapters_handlers/library_stage.py
# API библиотечного удаления подэтапов перевода главы (clean / translated / translation).

from fastapi import HTTPException
from scanlate.translator.logger import logger
from scanlate.translator.services.library_delete import delete_chapter_stage as _delete_chapter_stage
from scanlate.translator.services.library_paths import LibraryError


def delete_chapter_library_stage(
    chapter_id: int,
    stage: str,
    confirm: bool = False,
    *,
    confirm_legacy: bool = False,
    to_trash: bool | None = None,
):
    """Удаляет подэтап перевода. Без confirm возвращает предпросмотр (dry-run)."""
    try:
        return _delete_chapter_stage(
            chapter_id,
            stage,
            confirm=confirm,
            to_trash=to_trash,
            allow_legacy=confirm_legacy,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except LibraryError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except OSError as e:
        logger.error("Ошибка удаления этапа перевода '%s' главы %s: %s", stage, chapter_id, e)
        raise HTTPException(status_code=500, detail=f"Не удалось удалить этап перевода: {e}")
