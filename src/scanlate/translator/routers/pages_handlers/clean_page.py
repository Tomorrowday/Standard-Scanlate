import time
from fastapi import HTTPException
from scanlate.translator.database import get_db
from scanlate.translator.routers.pages_handlers.common import (
    clear_legacy_clean_backups,
    page_clean_lock,
)
from scanlate.translator.services.clean_history import (
    capture_clean_baseline,
    clear_clean_history,
    discard_last_clean_step,
    record_clean_step,
    resolve_existing_clean_path,
    undo_clean_step,
)
from scanlate.translator.services.page_service import clean_page_bubbles_service, revert_page_clean_service


def clean_page_bubbles(page_id: int, mode: str = "auto"):
    # Сериализуем операции клина одной страницы: чтение файла -> клин -> запись.
    # Порядок блокировок: page_clean_lock -> ml.lock (его берут модели внутри).
    with page_clean_lock(page_id):
        return _clean_page_bubbles_locked(page_id, mode)


def _clean_page_bubbles_locked(page_id: int, mode: str = "auto"):
    try:
        orig_path = ""
        existing_clean = None
        baseline = None
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT file_path, clean_path FROM pages WHERE id = ?", (page_id,))
            row = cur.fetchone()
            if row:
                orig_path = str(row["file_path"])
                existing_clean = resolve_existing_clean_path(orig_path, row["clean_path"])
                baseline = capture_clean_baseline(existing_clean)

        clean_path, new_status, stats, reshaped_boxes = clean_page_bubbles_service(page_id, clean_mode=mode)
        if row and baseline is not None and clean_path:
            if stats.get("skipped"):
                # Пустая страница ничего не перезаписала: шаг истории нужен только
                # если существующий clean реально остался на месте.
                if existing_clean:
                    record_clean_step(page_id, orig_path, clean_path, baseline)
            else:
                record_clean_step(page_id, orig_path, clean_path, baseline)
                clear_legacy_clean_backups(orig_path)
        if stats.get("skipped"):
            return {
                "success": True,
                "skipped": True,
                "clean_path": clean_path,
                "page_status": new_status,
                "whitened": 0,
                "inpainted": 0,
                "reshaped_boxes": reshaped_boxes,
            }
        return {
            "success": True,
            "clean_path": clean_path,
            "page_status": new_status,
            "whitened": stats["white"],
            "inpainted": stats["inpaint"],
            "reshaped_boxes": reshaped_boxes,
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def revert_page_clean(page_id: int):
    with page_clean_lock(page_id):
        return _revert_page_clean_locked(page_id)


def _revert_page_clean_locked(page_id: int):
    try:
        with get_db() as conn:
            cur = conn.cursor()
            cur.execute("SELECT file_path FROM pages WHERE id = ?", (page_id,))
            row = cur.fetchone()
            orig_path = str(row["file_path"]) if row and row["file_path"] else ""

        new_status = revert_page_clean_service(page_id)
        clear_clean_history(page_id)
        if orig_path:
            clear_legacy_clean_backups(orig_path)
        return {"success": True, "page_status": new_status, "message": "Клин страницы успешно откачен"}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def undo_last_clean_step(page_id: int):
    """Откатывает последний шаг клина из RAM-истории без удаления всего клина страницы."""
    with page_clean_lock(page_id):
        return _undo_last_clean_step_locked(page_id)


def _undo_last_clean_step_locked(page_id: int):
    with get_db() as conn:
        cur = conn.cursor()
        cur.execute("SELECT file_path, clean_path, status FROM pages WHERE id = ?", (page_id,))
        row = cur.fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Страница не найдена")

    orig_path = str(row["file_path"])
    clean_path = str(row["clean_path"]) if row["clean_path"] else ""

    result = undo_clean_step(page_id, clean_path or None)

    if result.status == "restored":
        return {
            "success": True,
            "restored_from_backup": True,
            "clean_path": clean_path,
            "page_status": row["status"],
            "timestamp": int(time.time() * 1000),
        }

    if result.status == "to_raw":
        # Первый клин: исходный скан не менялся — удаляем clean-файл и
        # возвращаем страницу к исходному статусу, как при полном откате клина.
        new_status = revert_page_clean_service(page_id)
        discard_last_clean_step(page_id)
        clear_legacy_clean_backups(orig_path)
        return {
            "success": True,
            "restored_from_backup": True,
            "clean_path": "",
            "page_status": new_status,
            "timestamp": int(time.time() * 1000),
        }

    if result.status == "empty":
        # Если истории больше нет — НЕ удаляем весь clean_path страницы,
        # чтобы повторный Ctrl+Z не уничтожил результат предыдущей работы.
        return {
            "success": False,
            "restored_from_backup": False,
            "clean_path": clean_path or None,
            "page_status": row["status"],
            "error": "Нет сохранённых шагов клина для отката",
        }

    return {
        "success": False,
        "restored_from_backup": False,
        "clean_path": clean_path or None,
        "page_status": row["status"],
        "error": result.error or "Не удалось откатить шаг клина",
    }
