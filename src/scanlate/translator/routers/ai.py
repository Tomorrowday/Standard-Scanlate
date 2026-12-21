# routers/ai.py
"""
Роутер AI (MangaOCR распознавание текста).
Зависимости: database.get_db, schemas.OcrRequest, services.ocr.ocr_image_region
"""

from fastapi import APIRouter
from scanlate.translator.schemas import OcrRequest
from scanlate.translator.routers import ai_handlers as _h

router = APIRouter(prefix="/api", tags=["AI"])


@router.post("/ocr")
def perform_ocr(req: OcrRequest):
    """Распознавание японского текста (MangaOCR) по координатам с учётом угла поворота (выполняется в threadpool)."""
    return _h.perform_ocr(req)
