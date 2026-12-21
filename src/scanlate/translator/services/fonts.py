# services/fonts.py
"""Реестр шрифтов манги из папки fonts/ и безопасная выдача файлов для UI."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

from scanlate.translator import config

FONT_EXTENSIONS = (".ttf", ".otf", ".woff", ".woff2")
FONT_MEDIA_TYPES = {
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

# Встроенные шрифты сохраняют прежние id/подписи, чтобы не ломать
# сохранённые значения font_family в БД и хоткеи 1..7.
LEGACY_FONT_META: Dict[str, tuple[str, str, int]] = {
    "v_CCFaceFront-Regular_v1.28": ("v_CCFaceFront", "v_CCFaceFront (Основной)", 1),
    "v_Augie_v1.03": ("v_Augie", "v_Augie Regular", 2),
    "v_BlambotCasual_v1.0": ("v_Blambot Casual", "v_Blambot Casual Regular", 3),
    "v_CCYadaYadaYada_Int_v1.40": ("v_CCYadaYadaYadaInt", "v_CCYadaYadaYadaInt Regular", 4),
    "v_MightyZeo2.0_v1.07": ("v_Mighty Zeo 2.0", "v_Mighty Zeo 2.0 Regular", 5),
    "Betina Script": ("Betina Script", "Betina Script", 6),
    "BirchCTT": ("BirchCTT", "BirchCTT Normal", 7),
}


def fonts_dir() -> Path:
    path = Path(config.FONTS_DIR)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _read_font_family(path: Path) -> str | None:
    """Читает человекочитаемое имя семейства шрифта (если установлен fontTools)."""
    try:
        from fontTools.ttLib import TTFont  # type: ignore

        with TTFont(str(path), fontNumber=0, lazy=True) as font:
            names = font["name"]
            for name_id in (16, 1):
                value = names.getDebugName(name_id)
                if value and value.strip():
                    return value.strip()
    except Exception:
        return None
    return None


def list_fonts(base_dir: Path | None = None) -> List[Dict[str, Any]]:
    """Сканирует папку шрифтов и возвращает список для интерфейса."""
    base = Path(base_dir) if base_dir is not None else fonts_dir()
    if not base.is_dir():
        return []

    items: List[Dict[str, Any]] = []
    seen_ids: Dict[str, int] = {}
    for path in sorted(base.iterdir(), key=lambda p: p.name.casefold()):
        if not path.is_file() or path.suffix.lower() not in FONT_EXTENSIONS:
            continue

        legacy = LEGACY_FONT_META.get(path.stem)
        family = _read_font_family(path)
        if legacy:
            font_id, label, order = legacy
        else:
            font_id = path.stem.strip() or path.name
            label = family or path.stem
            order = 100

        # Два файла с одинаковым именем семейства не должны перетирать друг друга.
        count = seen_ids.get(font_id, 0)
        if count:
            seen_ids[font_id] = count + 1
            font_id = f"{font_id} ({count + 1})"
        else:
            seen_ids[font_id] = 1

        items.append(
            {
                "id": font_id,
                "label": label,
                "filename": path.name,
                "order": order,
            }
        )

    items.sort(key=lambda item: (item["order"], item["label"].casefold(), item["filename"].casefold()))
    return items


def get_font_path(filename: str, base_dir: Path | None = None) -> Path:
    """Возвращает путь к файлу шрифта внутри папки fonts/ (без выхода за её пределы)."""
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or filename in (".", "..")
        or Path(filename).name != filename
    ):
        raise ValueError("Некорректное имя файла шрифта")

    base = (Path(base_dir) if base_dir is not None else fonts_dir()).resolve()
    suffix = Path(filename).suffix.lower()
    if suffix not in FONT_EXTENSIONS:
        raise ValueError("Неподдерживаемый формат шрифта")

    target = (base / filename).resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise ValueError("Файл шрифта вне папки fonts") from exc
    if not target.is_file():
        raise FileNotFoundError(filename)
    return target


__all__ = [
    "FONT_EXTENSIONS",
    "FONT_MEDIA_TYPES",
    "LEGACY_FONT_META",
    "fonts_dir",
    "get_font_path",
    "list_fonts",
]
