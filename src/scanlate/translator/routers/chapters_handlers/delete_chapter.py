from fastapi import HTTPException
from scanlate.translator.database import db_session
from scanlate.translator.logger import logger


def delete_chapter(chapter_id: int):
    with db_session() as cur:
        cur.execute("SELECT id FROM translator_chapters WHERE id = ?", (chapter_id,))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Глава не найдена")
        cur.execute("DELETE FROM chapter_links WHERE translator_chapter_id = ?", (chapter_id,))
        cur.execute("DELETE FROM translator_chapters WHERE id = ?", (chapter_id,))
    logger.info(f"Глава {chapter_id} удалена из проекта (каноническая глава сохранена).")
    return {"success": True, "message": "Глава удалена из проекта"}
