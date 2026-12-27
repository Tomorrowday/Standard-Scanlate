from typing import Dict, List, Any
from fastapi import HTTPException
from scanlate.translator.database import get_db, db_session
from scanlate.translator.config import natural_sort_key, get_available_detectors, get_available_cleaners
from scanlate.translator.logger import logger


def get_projects():
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT t.*, s.uid AS uid
            FROM translator_titles t
            LEFT JOIN series s ON s.id = t.canonical_series_id
            ORDER BY t.created_at DESC
            """
        )
        projects = [dict(row) for row in cursor.fetchall()]
    return {"success": True, "projects": projects}


def get_project_tree(title_id: int):
    """Загружает дерево тайтла без проблемы N+1 (одним пакетным запросом страниц)."""
    with get_db() as conn:
        cursor = conn.cursor()

        cursor.execute(
            """
            SELECT t.*, s.uid AS uid
            FROM translator_titles t
            LEFT JOIN series s ON s.id = t.canonical_series_id
            WHERE t.id = ?
            """,
            (title_id,),
        )
        title_row = cursor.fetchone()
        if not title_row:
            raise HTTPException(status_code=404, detail="Тайтл не найден")

        title = dict(title_row)
        # Синопсис — общее поле тайтла: приоритет у канонической серии трекера.
        try:
            cursor.execute("SELECT description FROM series WHERE id = ?", (title.get("canonical_series_id"),))
            _series_row = cursor.fetchone()
            if _series_row is not None and (_series_row["description"] or "").strip():
                title["description"] = _series_row["description"]
        except Exception:
            pass

        cursor.execute(
            """
            SELECT c.*, ch.uid AS uid
            FROM translator_chapters c
            LEFT JOIN chapters ch ON ch.id = c.canonical_chapter_id
            WHERE c.title_id = ?
            """,
            (title_id,),
        )
        chapters = [dict(row) for row in cursor.fetchall()]
        chapters.sort(key=lambda c: natural_sort_key(c["chapter_number"]))

        if chapters:
            chapter_ids = [ch["id"] for ch in chapters]
            placeholders = ",".join("?" for _ in chapter_ids)
            cursor.execute(
                f"SELECT * FROM pages WHERE chapter_id IN ({placeholders}) ORDER BY page_number ASC",
                chapter_ids
            )
            from scanlate.library.paths import file_version_token

            pages_by_chapter: Dict[int, List[Dict[str, Any]]] = {}
            for p_row in cursor.fetchall():
                p_dict = dict(p_row)
                # Версия файла в URL картинок: после замены raw/clean на диске
                # браузер получает новый URL и не показывает старый кэш.
                p_dict["source_version"] = file_version_token(p_dict.get("file_path"))
                p_dict["clean_version"] = (
                    file_version_token(p_dict.get("clean_path"))
                    if p_dict.get("clean_path")
                    else None
                )
                pages_by_chapter.setdefault(p_dict["chapter_id"], []).append(p_dict)

            for chapter in chapters:
                chapter["pages"] = pages_by_chapter.get(chapter["id"], [])
        else:
            for chapter in chapters:
                chapter["pages"] = []

    title["chapters"] = chapters
    title["available_detectors"] = get_available_detectors()
    title["available_cleaners"] = get_available_cleaners()
    return {"success": True, "title": title}


def delete_project(title_id: int):
    try:
        with db_session() as cur:
            cur.execute(
                """
                DELETE FROM chapter_links
                WHERE translator_chapter_id IN (
                    SELECT id FROM translator_chapters WHERE title_id = ?
                )
                """,
                (title_id,),
            )
            cur.execute("DELETE FROM series_links WHERE translator_title_id = ?", (title_id,))
            cur.execute("DELETE FROM translator_titles WHERE id = ?", (title_id,))
        with get_db() as conn:
            conn.execute("PRAGMA wal_checkpoint(PASSIVE)")
        return {"success": True, "message": "Проект успешно удалён"}
    except Exception as e:
        logger.error(f"Ошибка при удалении проекта {title_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
