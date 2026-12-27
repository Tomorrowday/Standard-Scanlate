# config.py
"""
Конфигурация приложения и системных путей: загрузка .env, каталоги данных и весов, списки моделей.
Зависимости: os, re, warnings, logging, pathlib, dotenv
"""

import os
import re
import warnings
import logging
from pathlib import Path
from typing import Dict, List
from dotenv import load_dotenv

# 1. Подавляем шумные предупреждения и логи сторонних библиотек
warnings.filterwarnings("ignore")
os.environ["TRANSFORMERS_VERBOSITY"] = "error"
os.environ["TQDM_DISABLE"] = "1"
os.environ["YOLO_VERBOSE"] = "False"
os.environ["ULTRALYTICS_AUTOINSTALL"] = "False"
logging.getLogger("transformers").setLevel(logging.ERROR)
logging.getLogger("ultralytics").setLevel(logging.ERROR)

# Настройка аллокатора PyTorch CUDA
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "max_split_size_mb:128")

# Отключаем torch.compile для Hayai OCR (нестабилен на Windows)
os.environ.setdefault("HAYAI_DISABLE_COMPILE", "1")

# Корень единого проекта Standard Scanlate
PROJECT_ROOT = Path(__file__).resolve().parents[3]
BASE_DIR = PROJECT_ROOT

# Загружаем переменные из общего .env в корне проекта
load_dotenv(PROJECT_ROOT / ".env")

# 1. Папка для файлов базы данных SQLite и словарей (SSD, вне git)
# data_dir проекта (единая БД лежит в data/scanlate.db) — согласуйте с MANGA_TRACKER_DATA_DIR.
DATA_DIR = PROJECT_ROOT / "data" / "translator"
DATA_DIR.mkdir(parents=True, exist_ok=True)
# Единая БД проекта (этап 3). Старые data/translator/manga_db.sqlite и
# data/tracker.db используются только как источник для scripts/merge_databases.py.
DB_PATH = Path(os.getenv("MANGA_SCANLATE_DB_PATH", str(PROJECT_ROOT / "data" / "scanlate.db")))
# Версия алгоритма замера кегля оригинала (original_font_size). При изменении
# алгоритма старые замеры сбрасываются в init_db и пересчитываются при открытии.
ORIGINAL_FONT_SIZE_METRIC_VERSION = 3

# 1.0. Папка с пользовательскими промптами для внешних LLM.
# Файлы создаются из встроенных шаблонов и не перезаписываются обновлениями.
_prompts_env = (os.getenv("MANGA_PROMPTS_DIR") or "").strip()
PROMPTS_DIR = (
    Path(_prompts_env).expanduser()
    if _prompts_env
    else PROJECT_ROOT / "data" / "prompts"
)
if not PROMPTS_DIR.is_absolute():
    PROMPTS_DIR = (PROJECT_ROOT / PROMPTS_DIR).resolve()
PROMPTS_DIR.mkdir(parents=True, exist_ok=True)

# 1.1. Отдельная база данных японско-русского словаря и исходники словарей
JP_DICT_DB_PATH = DATA_DIR / "jp_dict.sqlite"
DICT_SOURCES_DIR = DATA_DIR / "dictionaries"
DICT_SOURCES_DIR.mkdir(parents=True, exist_ok=True)

# 2. Папка для весов моделей (.pt, .onnx, чекпоинты) (SSD, вне git)
# Общие модели трекера и переводчика лежат прямо в models/.
# MANGA_MODELS_DIR позволяет вынести веса на другой диск.
_models_env = (os.getenv("MANGA_MODELS_DIR") or "").strip()
WEIGHTS_DIR = (
    Path(_models_env).expanduser()
    if _models_env
    else PROJECT_ROOT / "models"
)
if not WEIGHTS_DIR.is_absolute():
    WEIGHTS_DIR = (PROJECT_ROOT / WEIGHTS_DIR).resolve()
WEIGHTS_DIR.mkdir(parents=True, exist_ok=True)

# Кэш моделей (чтобы MangaOCR и Torch не качали всё в C:)
CACHE_DIR = WEIGHTS_DIR / "cache"
CACHE_DIR.mkdir(exist_ok=True)
os.environ["HF_HOME"] = str(CACHE_DIR / "huggingface")
os.environ["TORCH_HOME"] = str(CACHE_DIR / "torch")
os.environ["YOLO_CONFIG_DIR"] = str(CACHE_DIR / "ultralytics")

# Онлайн-режим для huggingface/transformers
os.environ["TRANSFORMERS_OFFLINE"] = "0"
os.environ["HF_HUB_OFFLINE"] = "0"

# Папки стандартных моделей: детекция баблов и клин (LaMa)
DETECT_MODELS_DIR = WEIGHTS_DIR / "detect-bubble"
DETECT_MODELS_DIR.mkdir(parents=True, exist_ok=True)

CLEAN_MODELS_DIR = WEIGHTS_DIR / "clean-lama"
CLEAN_MODELS_DIR.mkdir(parents=True, exist_ok=True)

OCR_MODELS_DIR = WEIGHTS_DIR / "ocr"
OCR_MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Папка TorchScript-моделей маски текста (U-Net, models/brush)
BRUSH_MODELS_DIR = WEIGHTS_DIR / "brush"
BRUSH_MODELS_DIR.mkdir(parents=True, exist_ok=True)

# Папка шрифтов манги (пользователь может добавлять свои .ttf/.otf/.woff/.woff2).
_fonts_env = (os.getenv("MANGA_FONTS_DIR") or "").strip()
FONTS_DIR = (
    Path(_fonts_env).expanduser()
    if _fonts_env
    else PROJECT_ROOT / "fonts"
)
if not FONTS_DIR.is_absolute():
    FONTS_DIR = (PROJECT_ROOT / FONTS_DIR).resolve()
FONTS_DIR.mkdir(parents=True, exist_ok=True)

from scanlate.models_catalog import (  # noqa: E402
    DEFAULT_BRUSH_FILENAME as _DEFAULT_BRUSH_FILENAME,
    DEFAULT_DETECTOR_FILENAME as _DEFAULT_DETECTOR_FILENAME,
    DEFAULT_OCR_MODEL_ID as _DEFAULT_OCR_MODEL_ID,
    model_version_key,
)

DEFAULT_OCR_MODEL = _DEFAULT_OCR_MODEL_ID
DEFAULT_DETECTOR_MODEL = _DEFAULT_DETECTOR_FILENAME
DEFAULT_BRUSH_MODEL = _DEFAULT_BRUSH_FILENAME

_detector_files = sorted(DETECT_MODELS_DIR.glob("*.pt"), key=lambda p: model_version_key(p.name), reverse=True)
YOLO_WEIGHTS_PATH = _detector_files[0] if _detector_files else DETECT_MODELS_DIR / DEFAULT_DETECTOR_MODEL
if not YOLO_WEIGHTS_PATH.exists() and (WEIGHTS_DIR / "yolo_manga.pt").exists():
    YOLO_WEIGHTS_PATH = WEIGHTS_DIR / "yolo_manga.pt"


def _default_library_root() -> Path:
    """Корень единой библиотеки артефактов.

    По умолчанию — <проект>/library, чтобы на чужой машине приложение не
    пыталось писать на случайный диск V:. Другой путь задаётся в .env
    (MANGA_LIBRARY_ROOT) или в настройках интерфейса.
    """
    env = os.getenv("MANGA_LIBRARY_ROOT")
    if env and env.strip():
        root = Path(env.strip()).expanduser()
        if not root.is_absolute():
            root = PROJECT_ROOT / root
        return root.resolve()
    return (PROJECT_ROOT / "library").resolve()


# Библиотека артефактов (страницы этапов) живёт отдельно от SSD-данных приложения.
LIBRARY_ROOT = _default_library_root()


def get_library_root() -> Path:
    """Текущий корень библиотеки (учитывает переопределение LIBRARY_ROOT)."""
    return Path(LIBRARY_ROOT).expanduser().resolve()


def get_available_detectors() -> Dict[str, str]:
    """Сканирует models/detect-bubble/*.pt и models/*.pt (новые версии первыми)."""
    detectors: Dict[str, str] = {}
    bubble_pt_files = sorted(
        list(DETECT_MODELS_DIR.glob("*.pt")),
        key=lambda p: model_version_key(p.name),
        reverse=True,
    )
    for f in bubble_pt_files:
        detectors[f.name] = f.name

    if not detectors:
        root_weights_pt = sorted(
            list(WEIGHTS_DIR.glob("*.pt")),
            key=lambda p: model_version_key(p.name),
            reverse=True,
        )
        for f in root_weights_pt:
            if "lama" not in f.name.lower() and "generator" not in f.name.lower():
                detectors[f.name] = f.name

    if not detectors:
        detectors[DEFAULT_DETECTOR_MODEL] = DEFAULT_DETECTOR_MODEL

    return detectors


def get_available_cleaners() -> Dict[str, str]:
    """Сканирует models/clean-lama/*.pt и models/*lama*.pt для моделей Inpainting."""
    cleaners: Dict[str, str] = {}

    lama_files = sorted(
        list(CLEAN_MODELS_DIR.glob("*.pt")),
        key=lambda p: model_version_key(p.name),
        reverse=True,
    )
    for f in lama_files:
        cleaners[f.name] = f.name

    root_lama = sorted(
        list(WEIGHTS_DIR.glob("*lama*.pt")),
        key=lambda p: model_version_key(p.name),
        reverse=True,
    )
    for f in root_lama:
        if f.name not in cleaners:
            cleaners[f.name] = f.name

    if not cleaners:
        cleaners["anime-manga-big-lama.pt"] = "anime-manga-big-lama.pt"

    return cleaners


def get_available_ocr_models() -> Dict[str, str]:
    """
    Сканирует models/ocr/ на подпапки с весами HuggingFace
    (обязательно: config.json и model.safetensors / pytorch_model.bin).
    Базовая/рекомендуемая модель — Hayai OCR v2.7 Supernova; она показывается
    первой. Дополнительно всегда доступна запасная manga-ocr-base из кэша HF.
    """
    ocr_models: Dict[str, str] = {
        DEFAULT_OCR_MODEL: f"{DEFAULT_OCR_MODEL} (базовая)"
    }

    if OCR_MODELS_DIR.exists():
        subdirs = sorted(
            [d for d in OCR_MODELS_DIR.iterdir() if d.is_dir()],
            key=lambda p: p.name.lower(),
        )
        for d in subdirs:
            has_config = (d / "config.json").exists()
            has_weights = (
                (d / "model.safetensors").exists()
                or (d / "pytorch_model.bin").exists()
                or any(d.glob("model-*.safetensors"))
            )
            if has_config and has_weights and d.name not in ocr_models:
                ocr_models[d.name] = d.name

    if "manga-ocr-base" not in ocr_models:
        ocr_models["manga-ocr-base"] = "manga-ocr-base (запасная)"

    return ocr_models


def get_available_brush_models() -> Dict[str, str]:
    """Сканирует models/brush/*.pt (новые версии первыми) и добавляет 'opencv'."""
    models: Dict[str, str] = {"opencv": "OpenCV (эвристика, без нейросети)"}
    brush_files = sorted(
        list(BRUSH_MODELS_DIR.glob("*.pt")),
        key=lambda p: model_version_key(p.name),
        reverse=True,
    )
    for f in brush_files:
        models[f.name] = f.name
    return models


# Настройки клина
LAMA_FORCE_GRAYSCALE = os.getenv("LAMA_FORCE_GRAYSCALE", "false").lower() in ("true", "1", "yes")
MAX_LAMA_DIM = int(os.getenv("MAX_LAMA_DIM", "2048"))

# U-Net-маска текста (models/brush): должно совпадать с imgsz обучения модели
DEFAULT_BRUSH_MAX_SIDE = 512
DEFAULT_BRUSH_THRESHOLD = 0.5
BRUSH_SIZE_MULTIPLE = 32


def natural_sort_key(s: str) -> List[object]:
    """Ключ натуральной сортировки строк с числами (например, 'Page 2' перед 'Page 10')."""
    return [int(text) if text.isdigit() else text.lower() for text in re.split(r'(\d+)', str(s))]
