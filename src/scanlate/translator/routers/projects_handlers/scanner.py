import os
import sqlite3
from pathlib import Path
from typing import Optional, Tuple, Set
from fastapi import HTTPException
from scanlate.translator.database import get_db
from scanlate.translator.schemas import ScanProjectRequest, AddChapterRequest
from scanlate.translator.config import natural_sort_key
from scanlate.translator.logger import logger
from scanlate.translator.services.library_paths import LibraryError, is_within, library_root
from scanlate.translator.services.library_canonical import create_translator_chapter
from scanlate.translator.services.library_import import (
    import_library_series,
    import_new_chapters,
    import_new_project,
    rescan_library_project,
)

VALID_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".jfif", ".avif"}
EXCLUDED_DIR_NAMES = {
    "clean", "cleaned", "translated", "export", "exports",
    "raw", "retouch", "upscale", "final", "translation",
    ".git", ".idea", "__pycache__", "logs",
}


def _has_image_subdirs(root_folder: Path) -> bool:
    """Проверяет, есть ли внутри root_folder подпапки с изображениями (главами)."""
    norm_root = os.path.normpath(str(root_folder)).lower()
    for root, dirs, files in os.walk(root_folder):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_DIR_NAMES]
        if os.path.normpath(root).lower() == norm_root:
            continue
        if any(Path(f).suffix.lower() in VALID_IMAGE_EXTENSIONS for f in files):
            return True
    return False


def _scan_and_insert_chapters(
    cur: sqlite3.Cursor,
    title_id: int,
    root_folder: Path,
    skip_existing: bool = False,
    existing_folders: Optional[Set[str]] = None,
    existing_names: Optional[Set[str]] = None,
    custom_chapter_name: Optional[str] = None
) -> Tuple[int, int, int]:
    added_chapters = 0
    added_pages = 0
    skipped_chapters = 0

    existing_folders = existing_folders or set()
    existing_names = existing_names or set()

    direct_files = [f for f in os.listdir(root_folder) if (root_folder / f).is_file()]
    direct_images = [f for f in direct_files if Path(f).suffix.lower() in VALID_IMAGE_EXTENSIONS]

    # Если в корне лежит обложка, но есть подпапки с главами и сканируется
    # весь тайтл (не задана конкретная глава) — не создаём главу из обложки.
    skip_root_direct = False
    if direct_images and not (custom_chapter_name and custom_chapter_name.strip()):
        skip_root_direct = _has_image_subdirs(root_folder)

    if direct_images and not skip_root_direct:
        norm_root = os.path.normcase(os.path.abspath(str(root_folder)))
        ch_name = (
            custom_chapter_name.strip()
            if custom_chapter_name and custom_chapter_name.strip()
            else root_folder.name
        )

        if skip_existing and (norm_root in existing_folders or ch_name.lower() in existing_names):
            return 0, 0, 1

        direct_images.sort(key=natural_sort_key)
        chapter_id, _canonical_chapter_id, _chapter_uid = create_translator_chapter(
            cur, title_id, ch_name, str(root_folder)
        )
        added_chapters += 1

        for i, img in enumerate(direct_images):
            cur.execute(
                "INSERT INTO pages (chapter_id, page_number, file_path) VALUES (?, ?, ?)",
                (chapter_id, i + 1, str(root_folder / img))
            )
            added_pages += 1

        return added_chapters, added_pages, skipped_chapters

    walk_dirs = []
    for root, dirs, files in os.walk(root_folder):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_DIR_NAMES]
        walk_dirs.append((root, dirs, files))

    walk_dirs.sort(key=lambda item: natural_sort_key(item[0]))

    for root, _, files in walk_dirs:
        if Path(root).name.lower() in EXCLUDED_DIR_NAMES:
            continue

        if skip_root_direct and os.path.normpath(root).lower() == os.path.normpath(str(root_folder)).lower():
            # Одиночные картинки в корне (обложка) не должны становиться главой
            continue

        images = [f for f in files if Path(f).suffix.lower() in VALID_IMAGE_EXTENSIONS]
        if not images:
            continue

        norm_root = os.path.normcase(os.path.abspath(root))
        chapter_name = Path(root).name

        if skip_existing and (norm_root in existing_folders or chapter_name.strip().lower() in existing_names):
            skipped_chapters += 1
            continue

        images.sort(key=natural_sort_key)
        chapter_id, _canonical_chapter_id, _chapter_uid = create_translator_chapter(
            cur, title_id, chapter_name, root
        )
        added_chapters += 1

        for i, img in enumerate(images):
            cur.execute(
                "INSERT INTO pages (chapter_id, page_number, file_path) VALUES (?, ?, ?)",
                (chapter_id, i + 1, os.path.join(root, img))
            )
            added_pages += 1

    return added_chapters, added_pages, skipped_chapters


def _discover_chapters(root_folder: Path, custom_chapter_name: Optional[str] = None) -> list[dict]:
    """Находит папки-главы с изображениями (без учёта служебных подпапок этапов)."""
    direct_files = [f for f in os.listdir(root_folder) if (root_folder / f).is_file()]
    direct_images = [
        root_folder / f for f in direct_files
        if Path(f).suffix.lower() in VALID_IMAGE_EXTENSIONS
    ]
    skip_root_direct = False
    if direct_images and not (custom_chapter_name and custom_chapter_name.strip()):
        skip_root_direct = _has_image_subdirs(root_folder)

    if direct_images and not skip_root_direct:
        ch_name = (
            custom_chapter_name.strip()
            if custom_chapter_name and custom_chapter_name.strip()
            else root_folder.name
        )
        direct_images.sort(key=lambda p: natural_sort_key(p.name))
        return [{"chapter_number": ch_name, "images": direct_images}]

    walk_dirs = []
    for root, dirs, files in os.walk(root_folder):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_DIR_NAMES]
        walk_dirs.append((root, dirs, files))
    walk_dirs.sort(key=lambda item: natural_sort_key(item[0]))

    chapters: list[dict] = []
    for root, _, files in walk_dirs:
        if Path(root).name.lower() in EXCLUDED_DIR_NAMES:
            continue
        if skip_root_direct and os.path.normpath(root).lower() == os.path.normpath(str(root_folder)).lower():
            continue
        images = [
            Path(root) / f for f in files
            if Path(f).suffix.lower() in VALID_IMAGE_EXTENSIONS
        ]
        if not images:
            continue
        images.sort(key=lambda p: natural_sort_key(p.name))
        chapters.append({"chapter_number": Path(root).name, "images": images})
    return chapters


def scan_project(req: ScanProjectRequest):
    folder = Path(req.folder_path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=400, detail="Папка не найдена или путь указан неверно")

    try:
        root = library_root()
        if is_within(folder, root):
            result = import_library_series(folder, req.name)
        else:
            chapters = _discover_chapters(folder)
            if not chapters:
                raise LibraryError("В папке не найдено изображений")
            result = import_new_project(req.name, chapters)
        chapters_count = result["chapters_added"]
        pages_count = result["pages_added"]
        logger.info(
            "Импортирован проект '%s' в библиотеку: %s глав, %s страниц.",
            req.name, chapters_count, pages_count,
        )
        return {
            "success": True,
            "title_id": result["title_id"],
            "message": f"Тайтл '{req.name}' добавлен! Глав: {chapters_count}, страниц: {pages_count}",
            "chapters_added": chapters_count,
            "pages_added": pages_count,
        }
    except HTTPException:
        raise
    except LibraryError as e:
        logger.warning("Отклонён импорт папки %s: %s", folder, e)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Ошибка сканирования папки: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def rescan_project(title_id: int):
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, folder_path FROM translator_titles WHERE id = ?", (title_id,))
        title_row = cursor.fetchone()
    if not title_row:
        raise HTTPException(status_code=404, detail="Тайтл не найден")

    try:
        result = rescan_library_project(title_id)
        added_pages = int(result.get("added_pages", 0))
        removed_pages = int(result.get("removed_pages", 0))
        updated_pages = int(result.get("updated_pages", 0))
        return {
            "success": True,
            "message": (
                f"Сверка завершена. Глав добавлено: {result['added_chapters']} "
                f"(пропущено: {result['skipped_chapters']}). "
                f"Страницы: +{added_pages} / −{removed_pages} / обновлено {updated_pages}."
            ),
            **result,
        }
    except LibraryError as e:
        logger.warning("Отклонён рескан тайтла %s: %s", title_id, e)
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        logger.error(f"Ошибка рескана проекта {title_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def add_chapters_to_title(title_id: int, req: AddChapterRequest):
    folder = Path(req.folder_path)
    if not folder.exists() or not folder.is_dir():
        raise HTTPException(status_code=400, detail="Папка не найдена или путь некорректен")

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT id, name FROM translator_titles WHERE id = ?", (title_id,))
        title_row = cursor.fetchone()
    if not title_row:
        raise HTTPException(status_code=404, detail="Тайтл не найден")

    try:
        chapters = _discover_chapters(folder, req.chapter_number)
        if not chapters:
            raise LibraryError("В папке не найдено изображений")
        result = import_new_chapters(title_id, chapters)
        logger.info(
            "В тайтл %s импортировано глав: %s, страниц: %s",
            title_id, result["chapters_added"], result["pages_added"],
        )
        return {
            "success": True,
            "message": f"Добавлено глав: {result['chapters_added']}, страниц: {result['pages_added']}",
            **result,
        }
    except LibraryError as e:
        logger.warning("Отклонено добавление главы в тайтл %s: %s", title_id, e)
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Ошибка добавления главы в тайтл {title_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
