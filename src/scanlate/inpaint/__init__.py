"""Общий слой inpainting (LaMa) для трекера и переводчика.

Доменные пакеты ``tracker`` и ``translator`` разделены по бизнес-задачам,
а не по моделям: ретушь сканов (трекер) и клин баблов (переводчик) используют
один и тот же TorchScript-чекпоинт LaMa (``anime-manga-big-lama.pt``).
Поэтому загрузка модели, поиск файла весов и базовая обёртка инференса живут
здесь, в одном месте.
"""
from __future__ import annotations

from .lama import AccurateLamaWrapper, find_lama_model_file, load_lama_script_model

__all__ = [
    "AccurateLamaWrapper",
    "find_lama_model_file",
    "load_lama_script_model",
]
