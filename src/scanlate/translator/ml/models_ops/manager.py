# ml/models_ops/manager.py
# Менеджер ML-моделей (MangaOCR, YOLO, LaMa), его синглтоны и точка предзагрузки

import gc
import logging
import threading
from typing import Optional, Dict, Any

import torch
from scanlate.core.gpu import GPU_LOCK
from scanlate.translator import config
from scanlate.inpaint import AccurateLamaWrapper, load_lama_script_model
from scanlate.translator.ml.models_ops.brush_wrapper import BrushMaskWrapper
from scanlate.translator.ml.models_ops.ocr_adapters import _create_ocr_engine
from scanlate.translator.ml.models_ops.vram import _get_device, release_vram

logger = logging.getLogger("manga_translator.ml")


class MLManager:
    """Менеджер ML-моделей: MangaOCR, YOLO, LaMa."""

    def __init__(self):
        self._device = _get_device()
        # Строка нужна для логов и ошибок без лишнего импорта torch.
        # Единый GPU-lock процесса (ретушь, переводчик, апскейлер MangaJaNai).
        self._lock = GPU_LOCK
        self._ocr_models: Dict[str, Any] = {}
        self._yolo_models: Dict[str, Any] = {}
        self._cleaners: Dict[str, Any] = {}
        self._brushes: Dict[str, Any] = {}
        logger.info(f"MLManager инициализирован. Устройство: {self._device}")

    @property
    def lock(self) -> threading.Lock:
        return self._lock

    @property
    def device(self) -> torch.device:
        return self._device

    @property
    def mocr(self):
        """Обратная совместимость: возвращает дефолтную модель OCR."""
        return self.get_ocr(config.DEFAULT_OCR_MODEL)

    def get_ocr(self, model_name: Optional[str] = None):
        """Возвращает инстанс OCR-движка по имени папки в models/ocr."""
        name = (model_name or config.DEFAULT_OCR_MODEL).strip()
        with self._lock:
            if name in self._ocr_models:
                return self._ocr_models[name]

            # Чтобы не копить в VRAM сразу несколько тяжёлых OCR-моделей при переключении в настройках,
            # очищаем предыдущие загруженные OCR-модели перед загрузкой новой
            if self._ocr_models:
                self._ocr_models.clear()
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            try:
                engine = _create_ocr_engine(name, self._device)
            except Exception as exc:
                message = str(exc)
                if "out of memory" in message.casefold():
                    raise RuntimeError(
                        f"Недостаточно видеопамяти для OCR-модели '{name}'. "
                        "Выберите модель полегче (manga-ocr-base) или запустите на CPU (MANGA_DEVICE=cpu)."
                    ) from exc
                raise
            self._ocr_models[name] = engine
            return engine

    def load_manga_ocr(self, model_name: str | None = None):
        return self.get_ocr(model_name or config.DEFAULT_OCR_MODEL)

    def _resolve_yolo_path(self, name: str) -> Optional[str]:
        """Ищет файл детектора; если сохранённое имя отсутствует — берёт доступную модель."""
        candidates = [
            config.DETECT_MODELS_DIR / name,
            config.WEIGHTS_DIR / name,
            config.BASE_DIR / name,
        ]
        for p in candidates:
            if p.is_file():
                return str(p)

        # Старые БД/настройки могли ссылаться на yolo_manga.pt, которого нет.
        # На свежей установке есть v3.3.pt — используем первую реально найденную модель.
        for candidate_name in config.get_available_detectors():
            for folder in (config.DETECT_MODELS_DIR, config.WEIGHTS_DIR, config.BASE_DIR):
                candidate = folder / candidate_name
                if candidate.is_file():
                    if candidate_name != name:
                        logger.warning(
                            "Модель детектора '%s' не найдена, использую '%s'",
                            name,
                            candidate_name,
                        )
                    return str(candidate)
        return None

    def get_yolo(self, model_name: Optional[str] = None):
        """Возвращает YOLO модель по имени файла или пути (по умолчанию — свежая версия)."""
        if model_name:
            name = model_name.strip()
        else:
            available = config.get_available_detectors()
            name = next(iter(available)) if available else config.DEFAULT_DETECTOR_MODEL
        with self._lock:
            if name in self._yolo_models:
                return self._yolo_models[name]

            # Не копим старые веса в VRAM при переключении модели в настройках.
            if self._yolo_models:
                self._yolo_models.clear()
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            target_path = self._resolve_yolo_path(name)
            if not target_path:
                raise FileNotFoundError(
                    f"Модель детектора баблов '{name}' не найдена. "
                    "Скачайте детектор в Настройках → Модели или положите .pt-файл в models/detect-bubble/."
                )

            logger.info(f"Загрузка YOLO: {target_path}")
            try:
                from ultralytics import YOLO
                yolo_instance = YOLO(target_path)
            except Exception as exc:
                raise RuntimeError(f"Не удалось загрузить модель детектора '{target_path}': {exc}") from exc
            self._yolo_models[name] = yolo_instance
            return yolo_instance

    def load_cleaner(self, name: str = "anime-manga-big-lama.pt"):
        """Загружает модель LaMa."""
        if not name or name == "simple_lama":
            name = "anime-manga-big-lama.pt"

        with self._lock:
            if name in self._cleaners:
                return self._cleaners[name]

            if self._cleaners:
                self._cleaners.clear()
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            candidates = [
                config.CLEAN_MODELS_DIR / name,
                config.WEIGHTS_DIR / name,
                config.BASE_DIR / name,
            ]
            target_path = None
            for p in candidates:
                if p.exists():
                    target_path = str(p)
                    break

            if not target_path:
                all_pt = list(config.CLEAN_MODELS_DIR.glob("*.pt")) or list(config.WEIGHTS_DIR.glob("*lama*.pt"))
                if all_pt:
                    target_path = str(all_pt[0])
                else:
                    raise FileNotFoundError(f"Файл модели клинера '{name}' не найден в папке models/")

            logger.info(f"Загрузка TorchScript LaMa: {target_path}")
            try:
                base_model = load_lama_script_model(target_path, self._device)
            except Exception as exc:
                if "out of memory" in str(exc).casefold():
                    raise RuntimeError(
                        "Недостаточно видеопамяти для загрузки LaMa. "
                        "Закройте другие ML-задачи или запустите на CPU (MANGA_DEVICE=cpu)."
                    ) from exc
                raise
            wrapper = AccurateLamaWrapper(base_model, self._device, self._lock)
            self._cleaners[name] = wrapper
            return wrapper

    def load_brush(self, name: str):
        """Загружает TorchScript-модель маски текста из models/brush (U-Net, 4 канала)."""
        if not name:
            raise FileNotFoundError("Имя модели клина-маски не задано (models/brush)")

        with self._lock:
            if name in self._brushes:
                return self._brushes[name]

            if self._brushes:
                self._brushes.clear()
                gc.collect()
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

            candidates = [
                config.BRUSH_MODELS_DIR / name,
                config.WEIGHTS_DIR / name,
            ]
            target_path = None
            for p in candidates:
                if p.exists():
                    target_path = str(p)
                    break

            if not target_path:
                raise FileNotFoundError(f"Файл модели маски текста '{name}' не найден в папке models/brush/")

            logger.info(f"Загрузка TorchScript U-Net (маска текста): {target_path}")
            try:
                base_model = torch.jit.load(target_path, map_location=self._device)
                base_model.eval()
                # Проверка контракта: вход (1,4,64,64) -> выход (1,1,64,64)
                with torch.inference_mode():
                    probe = torch.zeros(1, 4, 64, 64, dtype=torch.float32, device=self._device)
                    probe_out = base_model(probe)
            except Exception as e:
                raise RuntimeError(f"Не удалось загрузить модель маски текста '{name}': {e}")

            expected_shape = (1, 1, 64, 64)
            if tuple(probe_out.shape) != expected_shape:
                raise RuntimeError(
                    f"Модель маски текста '{name}' вернула форму {tuple(probe_out.shape)}, "
                    f"ожидалась {expected_shape}"
                )

            wrapper = BrushMaskWrapper(base_model, self._device, self._lock)
            self._brushes[name] = wrapper
            return wrapper

    def preload_all(self, cfg: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Прогревает настроенные модели (YOLO, OCR, LaMa, U-Net, NLP словаря) в VRAM/RAM.

        Ошибка загрузки одной модели не мешает остальным: она возвращается в
        ``errors``, а успешно загруженные — в ``loaded``.
        """
        cfg = cfg or {}
        vram_before = 0.0
        if torch.cuda.is_available():
            vram_before = torch.cuda.memory_allocated() / (1024 * 1024)

        loaded: list[str] = []
        errors: Dict[str, str] = {}

        tasks = [
            (
                "detector",
                lambda: self.get_yolo(cfg.get("detector_model") or None),
            ),
            (
                "ocr",
                lambda: self.get_ocr(cfg.get("ocr_model") or config.DEFAULT_OCR_MODEL),
            ),
            (
                "cleaner",
                lambda: self.load_cleaner(cfg.get("clean_model") or "anime-manga-big-lama.pt"),
            ),
        ]
        brush_name = str(cfg.get("brush_model") or "opencv").strip()
        if brush_name and brush_name.casefold() != "opencv":
            tasks.append(("brush", lambda: self.load_brush(brush_name)))

        for name, loader in tasks:
            try:
                loader()
                loaded.append(name)
                logger.info(f"Прогрев модели: {name} загружена.")
            except Exception as exc:
                errors[name] = str(exc)
                logger.warning(f"Прогрев модели {name} не удался: {exc}")

        try:
            from scanlate.translator.services.dictionary_ops.analyzer import dict_engine

            nlp_mode = str(cfg.get("dict_nlp_mode") or "auto")
            if dict_engine.warmup(nlp_mode):
                loaded.append("dictionary")
            else:
                errors["dictionary"] = "Не удалось инициализировать NLP-модель словаря"
        except Exception as exc:
            errors["dictionary"] = str(exc)
            logger.warning(f"Прогрев NLP-моделей словаря не удался: {exc}")

        vram_after = 0.0
        if torch.cuda.is_available():
            vram_after = torch.cuda.memory_allocated() / (1024 * 1024)

        logger.info(
            "Прогрев моделей завершён: загружено %s, ошибок %s (VRAM %.1f → %.1f МБ).",
            loaded,
            list(errors.keys()),
            vram_before,
            vram_after,
        )
        return {
            "vram_before_mb": round(vram_before, 1),
            "vram_after_mb": round(vram_after, 1),
            "loaded": loaded,
            "errors": errors,
        }

    def release_vram(self):
        return release_vram()

    def unload_all(self) -> Dict[str, Any]:
        """Полностью выгружает все модели (OCR, YOLO, LaMa, GiNZA/SudachiPy) из VRAM и RAM.

        Возвращает статистику освобождённой видеопамяти в мегабайтах.
        """
        vram_before = 0.0
        if torch.cuda.is_available():
            vram_before = torch.cuda.memory_allocated() / (1024 * 1024)

        with self._lock:
            self._ocr_models.clear()
            self._yolo_models.clear()
            self._cleaners.clear()
            self._brushes.clear()

        # Словарные NLP-пайплайны живут в отдельном движке. Импорт внутри метода,
        # чтобы не создавать циклическую зависимость ml -> services при старте.
        try:
            from scanlate.translator.services.dictionary_ops.analyzer import dict_engine
            dict_engine.unload_models()
        except Exception as e:
            logger.warning(f"Не удалось выгрузить NLP-модели словаря: {e}")

        gc.collect()
        if torch.cuda.is_available():
            torch.cuda.empty_cache()

        vram_after = 0.0
        if torch.cuda.is_available():
            vram_after = torch.cuda.memory_allocated() / (1024 * 1024)

        logger.info(
            f"Все ML-модели выгружены: VRAM до {vram_before:.1f} МБ, после {vram_after:.1f} МБ."
        )
        return {
            "vram_before_mb": round(vram_before, 1),
            "vram_after_mb": round(vram_after, 1),
            "freed_mb": round(max(0.0, vram_before - vram_after), 1),
        }


# Экземпляры синглтона
ml = MLManager()
ml_manager = ml


def load_ml_models(preload: bool = False) -> MLManager:
    logger.info(f"Инициализация моделей (устройство: {ml.device})...")
    if preload:
        try:
            ml.load_manga_ocr()
        except Exception as e:
            logger.warning(f"Предзагрузка MangaOCR пропущена: {e}")
        try:
            ml.get_yolo()
        except Exception as e:
            logger.warning(f"Предзагрузка YOLO пропущена: {e}")
    return ml


__all__ = ["MLManager", "ml", "ml_manager", "load_ml_models"]
