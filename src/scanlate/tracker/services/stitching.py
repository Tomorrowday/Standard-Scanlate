"""Склейка разворотов манги (перенесено из проекта «Склейка страниц»).

Две страницы склеиваются в один PNG. По умолчанию слева ставится страница
с большим номером, справа — с меньшим (манга читается справа налево).
Результат при необходимости уменьшается под максимальную сторону и
сохраняется рядом с левой страницей.
"""

from __future__ import annotations

import re
from pathlib import Path

from PIL import Image


def natural_key(value: str) -> list[tuple[int, object]]:
    """Ключ «естественной» сортировки: «2» < «10»."""
    return [
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", value)
        if part
    ]


def output_name(first: Path, second: Path) -> str:
    """Имя результата без дублирования общего префикса: 002 + 003 → 002-003.png."""
    m1 = re.match(r"^(.*?)(\d+)$", first.stem)
    m2 = re.match(r"^(.*?)(\d+)$", second.stem)
    if m1 and m2 and m1.group(1) == m2.group(1):
        lo, hi = sorted((m1.group(2), m2.group(2)), key=int)
        return f"{m1.group(1)}{lo}-{hi}.png"
    lo, hi = sorted((first.stem, second.stem), key=natural_key)
    return f"{lo}-{hi}.png"


def fit_into(width: int, height: int, max_side: int) -> tuple[int, int]:
    """Вписать в квадрат max_side × max_side с сохранением пропорций.

    max_side <= 0 — без ограничения; картинка никогда не увеличивается.
    """
    if max_side <= 0 or max(width, height) <= max_side:
        return width, height
    scale = max_side / max(width, height)
    return max(1, round(width * scale)), max(1, round(height * scale))


def flatten(image: Image.Image) -> Image.Image:
    """RGBA → RGB на белом фоне (страницы манги всегда на белой бумаге)."""
    if image.mode == "RGBA":
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def load_rgba(path: Path) -> Image.Image:
    with Image.open(path) as image:
        image.load()
        return image.convert("RGBA")


def combine(left: Image.Image, right: Image.Image) -> Image.Image:
    """Поставить страницы вплотную; при разной высоте — выровнять по центру."""
    height = max(left.height, right.height)
    canvas = Image.new("RGBA", (left.width + right.width, height), "white")
    canvas.alpha_composite(left, (0, (height - left.height) // 2))
    canvas.alpha_composite(right, (left.width, (height - right.height) // 2))
    return canvas


def combined_size(left_path: Path, right_path: Path) -> tuple[int, int]:
    """Итоговый размер разворота до масштабирования (без полной загрузки)."""
    with Image.open(left_path) as left, Image.open(right_path) as right:
        return left.width + right.width, max(left.height, right.height)


def stitch_pair(
    left_path: Path,
    right_path: Path,
    max_side: int,
    out_path: Path,
) -> tuple[int, int, Path]:
    """Склеить две страницы и сохранить PNG. Возвращает (ширина, высота, путь)."""
    merged = combine(load_rgba(left_path), load_rgba(right_path))
    width, height = merged.size
    new_w, new_h = fit_into(width, height, max_side)
    if (new_w, new_h) != (width, height):
        merged = merged.resize((new_w, new_h), Image.LANCZOS)
    out_path = Path(out_path)
    flatten(merged).save(out_path, "PNG", optimize=True)
    return new_w, new_h, out_path


def unique_path(path: Path) -> Path:
    """Не перезаписывать: 002-003 (2).png, (3) …"""
    counter = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({counter}){path.suffix}")
        if not candidate.exists():
            return candidate
        counter += 1
