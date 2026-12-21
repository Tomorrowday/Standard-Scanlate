from fastapi import HTTPException
from scanlate.translator.services.cleaner import release_vram
from scanlate.translator.services.page_service_ops.active_settings import get_active_global_settings
from scanlate.translator.ml.models import ml
from scanlate.translator.logger import logger


def release_vram_endpoint():
    try:
        release_vram()
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


def preload_all_models_endpoint():
    """Прогревает все настроенные нейросети (YOLO, OCR, LaMa, U-Net, NLP) в VRAM/RAM."""
    try:
        cfg = get_active_global_settings()
        stats = ml.preload_all(cfg)
        errors = stats.get("errors") or {}
        logger.info(
            "Ручной прогрев моделей: загружено {loaded}, ошибок {err_count} (VRAM {before} → {after} МБ).".format(
                loaded=", ".join(stats.get("loaded") or []) or "—",
                err_count=len(errors),
                before=stats.get("vram_before_mb", 0.0),
                after=stats.get("vram_after_mb", 0.0),
            )
        )
        return {"success": not errors, **stats}
    except Exception as e:
        logger.error(f"Ошибка прогрева моделей: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def unload_all_models_endpoint():
    """Полностью выгружает все нейросети (YOLO, OCR, LaMa, GiNZA/SudachiPy) из VRAM и RAM."""
    try:
        stats = ml.unload_all()
        logger.info(
            "Ручная выгрузка моделей: освобождено {freed} МБ VRAM ({before} → {after} МБ).".format(
                freed=stats.get("freed_mb", 0.0),
                before=stats.get("vram_before_mb", 0.0),
                after=stats.get("vram_after_mb", 0.0),
            )
        )
        return {"success": True, **stats}
    except Exception as e:
        logger.error(f"Ошибка выгрузки моделей: {e}")
        raise HTTPException(status_code=500, detail=str(e))
