# routers/ai_handlers/__init__.py
# Пакет обработчиков AI-роутера: OCR области бабла
from scanlate.translator.routers.ai_handlers.ocr_endpoint import perform_ocr

__all__ = [
    "perform_ocr",
]
