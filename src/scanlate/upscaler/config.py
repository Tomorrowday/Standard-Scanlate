"""Константы и ошибки доменного пакета апскейлера MangaJaNai."""
from __future__ import annotations

from pathlib import Path
from typing import Any

# Автопоиск headless-бэкенда MangaJaNai Converter GUI.
# Приоритет: MANGA_UPSCALER_EXE / настройка, затем соседняя папка
# MangaJaNaiConverterGui рядом с проектом или внутри него, затем PATH.
DEFAULT_EXE_PATH: Path | None = None
EXE_RELATIVE_CANDIDATE = Path("MangaJaNaiConverterGui") / "inference" / "mangajanai_upscale.exe"

# Профиль по умолчанию из плана этапа 5.
DEFAULT_PRESET = "manga"
DEFAULT_FORMAT = "png"
DEFAULT_SCALE = 2
DEFAULT_FILENAME_TEMPLATE = "%filename%"
# Считать цветной любую страницу с заметным цветом, даже если цвет занимает
# небольшую часть листа (например, цветной логотип на серой странице).
DEFAULT_GRAY_THRESHOLD = "1"
DEFAULT_PROFILE_FLAGS: tuple[str, ...] = (
    "--no-config",
    "--preset",
    DEFAULT_PRESET,
    "--gray-threshold",
    DEFAULT_GRAY_THRESHOLD,
    "--format",
    DEFAULT_FORMAT,
    "--scale",
    str(DEFAULT_SCALE),
    "--filename",
    DEFAULT_FILENAME_TEMPLATE,
    "--overwrite",
    "--progress",
    "lines",
    "--control",
    "stdin",
)
DEFAULT_PROFILE: dict[str, Any] = {
    "name": "manga-2x-png",
    "label": "MangaJaNai · preset manga · 2× PNG",
    "preset": DEFAULT_PRESET,
    "format": DEFAULT_FORMAT,
    "scale": DEFAULT_SCALE,
    "filename": DEFAULT_FILENAME_TEMPLATE,
    "overwrite": True,
    "progress": "lines",
    "control": "stdin",
    "flags": list(DEFAULT_PROFILE_FLAGS),
}

# Форматы, которые принимает/выдаёт MangaJaNai на входных/выходных папках.
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}

# Верхняя граница ожидания --version / --list-devices.
PROBE_TIMEOUT_SEC = 20.0


class UpscalerError(Exception):
    """Ошибка апскейлера с пользовательским сообщением и HTTP-статусом."""

    status_code = 400

    def __init__(self, detail: str, status_code: int | None = None):
        super().__init__(detail)
        self.detail = detail
        if status_code is not None:
            self.status_code = status_code


class UpscalerNotFoundError(UpscalerError):
    status_code = 404


class UpscalerConflictError(UpscalerError):
    status_code = 409
