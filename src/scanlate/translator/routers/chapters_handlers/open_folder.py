import os
import subprocess
import sys
from pathlib import Path

from fastapi import HTTPException
import scanlate.translator.services.chapter_service as chapter_service


def _open_folder_in_explorer(target: Path) -> None:
    if os.name == "nt":
        os.startfile(str(target))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(target)])
    else:
        subprocess.Popen(["xdg-open", str(target)])


def open_chapter_raw_folder(chapter_id: int):
    """Открывает папку raw главы в проводнике ОС."""
    folder = chapter_service.get_chapter_raw_folder_path(chapter_id)
    if not folder:
        raise HTTPException(status_code=404, detail="Папка raw главы не найдена")

    target = Path(folder)
    try:
        target.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось создать папку raw: {exc}") from exc

    try:
        _open_folder_in_explorer(target)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть папку raw: {exc}") from exc

    return {"success": True, "path": str(target)}
