import os
import mimetypes
import threading
from fastapi import HTTPException
from fastapi.responses import Response, FileResponse
from scanlate.library.paths import page_clean_dir

# Блокировки клина по странице: два параллельных запроса spot_clean/brush_clean
# к одной странице не должны одновременно читать и перезаписывать clean/*.png.
# ВАЖНО: lock действует в пределах одного процесса. При запуске uvicorn с
# несколькими воркерами нужен файловый lock (сейчас приложение работает в
# одном процессе, см. docs/architecture-decisions.md).
_page_clean_locks: dict[int, threading.Lock] = {}
_page_clean_locks_guard = threading.Lock()


def page_clean_lock(page_id: int) -> threading.Lock:
    """Возвращает per-page блокировку операций клина (чтение-клин-запись)."""
    with _page_clean_locks_guard:
        return _page_clean_locks.setdefault(page_id, threading.Lock())


def clear_legacy_clean_backups(orig_path: str) -> None:
    """Удаляет оставшиеся на диске старые полные бэкапы клина этой страницы."""
    if not orig_path:
        return
    clean_dir = page_clean_dir(orig_path)
    if not clean_dir.exists():
        return
    base_name = os.path.splitext(os.path.basename(orig_path))[0]
    prefix = f"{base_name}_undo_backup"
    for fname in os.listdir(str(clean_dir)):
        if fname.startswith(prefix) and fname.endswith(".png"):
            try:
                os.remove(os.path.join(str(clean_dir), fname))
            except Exception:
                pass


def cleanup_other_pages_clean_backups(current_orig_path: str) -> None:
    """Удаляет легаси-бэкапы *_undo_backup*.png других страниц в папке clean/."""
    if not current_orig_path:
        return
    clean_dir = page_clean_dir(current_orig_path)
    if not clean_dir.exists():
        return

    current_base = os.path.splitext(os.path.basename(current_orig_path))[0]
    keep_prefixes = (f"{current_base}_undo_backup_", f"{current_base}_undo_backup.png")

    for fname in os.listdir(str(clean_dir)):
        if "_undo_backup" in fname and fname.endswith(".png"):
            if not fname.startswith(keep_prefixes):
                try:
                    os.remove(os.path.join(str(clean_dir), fname))
                except Exception:
                    pass


def serve_image_file_safely(file_path: str, no_cache: bool = False) -> Response:
    """
    Отдаёт изображение страницы через FileResponse (стриминг, ETag, Last-Modified).

    no_cache=True нужен для clean-image: после кисти/точечного клина браузер не
    должен показывать старый заклиненный скан из кэша.
    """
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Файл изображения не найден на диске")

    mime_type, _ = mimetypes.guess_type(file_path)
    if not mime_type:
        mime_type = "image/png" if file_path.lower().endswith(".png") else "image/jpeg"

    cache_control = "no-cache" if no_cache else "public, max-age=3600"
    return FileResponse(
        path=file_path,
        media_type=mime_type,
        headers={"Cache-Control": cache_control},
    )
