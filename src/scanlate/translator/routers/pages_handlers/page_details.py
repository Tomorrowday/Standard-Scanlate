import os
from fastapi import HTTPException
from scanlate.translator.database import get_db
from scanlate.translator.routers.pages_handlers.common import cleanup_other_pages_clean_backups
from scanlate.translator.services.clean_history import clear_other_clean_histories


def get_page_details(page_id: int, cleanup_backups: bool = True):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT p.id, p.chapter_id, p.page_number, p.file_path, p.clean_path, p.status,
                   c.title_id, t.default_font_size, t.auto_font_scale_with_base
            FROM pages p
            JOIN translator_chapters c ON c.id = p.chapter_id
            JOIN translator_titles t ON t.id = c.title_id
            WHERE p.id = ?
            """,
            (page_id,)
        )
        row = cursor.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Страница не найдена")

    page_data = dict(row)
    # Пакетный экспорт запрашивает детали каждой страницы и не должен
    # удалять undo-бэкап клина открытой сейчас страницы.
    if cleanup_backups:
        # RAM-история отката клина живёт только у активной страницы.
        clear_other_clean_histories(int(page_data["id"]))
        if page_data.get("file_path"):
            cleanup_other_pages_clean_backups(str(page_data["file_path"]))

    # У каждой страницы есть источник и текущая версия (canonical/legacy).
    from scanlate.library.paths import (
        chapter_source_pages,
        clean_path_matches_source,
        find_chapter_root,
    )

    file_path = page_data.get("file_path")
    if page_data.get("clean_path") and not os.path.exists(page_data["clean_path"]):
        page_data["clean_path"] = None
    if (
        page_data.get("clean_path")
        and file_path
        and not clean_path_matches_source(page_data["clean_path"], file_path)
    ):
        # Клин от старого скана другого разрешения — не показываем как текущий.
        page_data["clean_path"] = None
    source_path = file_path
    current_path = page_data.get("clean_path") or file_path
    translated_path = None
    if file_path:
        root = find_chapter_root(file_path)
        if root is not None:
            _stage, _dir, sources = chapter_source_pages(root)
            if sources:
                # Источник — исходник raw (если есть), иначе текущая раскладка главы.
                raw_files = chapter_source_pages(root, priority=("raw",))[2]
                stem = os.path.splitext(os.path.basename(file_path))[0].casefold()
                match = next((p for p in (raw_files or sources) if p.stem.casefold() == stem), None)
                if match is not None:
                    source_path = str(match)
            try:
                from scanlate.library.paths import page_translated_dir

                translated_dir = page_translated_dir(file_path)
                if translated_dir.is_dir():
                    candidates = [
                        p
                        for p in translated_dir.iterdir()
                        if p.is_file()
                        and p.stem.casefold()
                        == os.path.splitext(os.path.basename(file_path))[0].casefold()
                    ]
                    if candidates:
                        translated_path = str(sorted(candidates, key=lambda p: p.name)[0])
            except OSError:
                translated_path = None
    page_data["source_path"] = source_path
    page_data["current_path"] = current_path
    page_data["translated_path"] = translated_path
    from scanlate.library.paths import file_version_token

    page_data["source_version"] = file_version_token(source_path)
    page_data["clean_version"] = (
        file_version_token(page_data.get("clean_path"))
        if page_data.get("clean_path")
        else None
    )

    return {"success": True, "page": page_data}
