# routers/fonts.py
"""API шрифтов манги: список файлов из fonts/ и отдача самих файлов."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from scanlate.translator.services.fonts import FONT_MEDIA_TYPES, get_font_path, list_fonts

router = APIRouter(prefix="/api/fonts", tags=["Fonts"])


@router.get("")
def get_fonts_endpoint():
    """Список доступных шрифтов из папки fonts/."""
    return {"success": True, "fonts": list_fonts()}


@router.get("/{filename}")
def get_font_file_endpoint(filename: str):
    """Отдаёт файл шрифта по имени из папки fonts/."""
    try:
        path = get_font_path(filename)
    except (ValueError, FileNotFoundError):
        raise HTTPException(status_code=404, detail="Шрифт не найден")
    media_type = FONT_MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(
        str(path),
        media_type=media_type,
        filename=path.name,
        headers={"Cache-Control": "no-cache"},
    )
