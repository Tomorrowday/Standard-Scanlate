"""Ленивый обработчик OCR: cv2/torch импортируются только при запросе."""
from __future__ import annotations

import importlib
from typing import Any


def __getattr__(name: str) -> Any:
    if name == "perform_ocr":
        module = importlib.import_module(f"{__name__}.ocr_endpoint")
        return getattr(module, name)
    raise AttributeError(name)


__all__ = ["perform_ocr"]
