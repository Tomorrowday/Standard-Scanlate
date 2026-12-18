"""Каталог ML-моделей Standard Scanlate: статус, пути, ссылки и загрузка.

Модели не входят в git и release-архив. Стандартные файлы с публичных
HuggingFace-репозиториев можно скачать из интерфейса или CLI, а кастомные
OCR-модели с ``trust_remote_code`` пользователь может положить вручную в
``models/ocr/<имя>/`` — каталог покажет статус и точный путь.
"""
from __future__ import annotations

import os
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

DOWNLOAD_HINT_CUSTOM_OCR = (
    "Положите папку модели в models/ocr/<имя>/ (config.json + веса + файлы "
    "tokenizer/processor и *.py, если модель требует trust_remote_code). "
    "Можно скачать командой: hf download <repo_id> --local-dir models/ocr/<имя>"
)


@dataclass(frozen=True)
class ModelSpec:
    id: str
    kind: str  # detector | cleaner | brush | ocr
    title: str
    description: str
    repo_id: str
    required: bool = False
    auto_download: bool = True
    filename: str | None = None  # файл в репозитории (для mode="file")
    destination: str | None = None  # путь относительно models/ (для file/dir)
    download_mode: str = "file"  # file | dir | hf_cache
    size_hint: str = ""
    vram_hint: str = ""
    license_note: str = ""
    manual_hint: str = ""

    @property
    def repo_url(self) -> str:
        return f"https://huggingface.co/{self.repo_id}"

    @property
    def command(self) -> str:
        if not self.auto_download:
            return ""
        if self.download_mode == "file" and self.filename:
            return f"hf download {self.repo_id} {self.filename} --local-dir models/{Path(self.destination or '').parent.as_posix()}"
        if self.download_mode == "dir" and self.destination:
            return f"hf download {self.repo_id} --local-dir models/{self.destination}"
        return f"hf download {self.repo_id}"


MODEL_SPECS: tuple[ModelSpec, ...] = (
    ModelSpec(
        id="detect-bubble-v3.3",
        kind="detector",
        title="Детектор баблов v3.3 (YOLO)",
        description="Основной детектор речевых баблов и текста на странице.",
        repo_id="TomorrowDay/Detect-bubble-on-manga",
        filename="v3.3.pt",
        destination="detect-bubble/v3.3.pt",
        required=True,
        auto_download=True,
        size_hint="~113 МБ",
        vram_hint="от 2 ГБ VRAM (на CPU тоже работает, медленнее)",
        license_note="Лицензия репозитория HuggingFace; веса не распространяются вместе с проектом.",
    ),
    ModelSpec(
        id="anime-manga-big-lama",
        kind="cleaner",
        title="LaMa — клин баблов (anime-manga-big-lama)",
        description="Inpainting-модель для удаления текста с манга-страниц (переводчик и ретушь).",
        repo_id="TomorrowDay/anime-manga-big-lama",
        filename="anime-manga-big-lama.pt",
        destination="clean-lama/anime-manga-big-lama.pt",
        required=True,
        auto_download=True,
        size_hint="~206 МБ",
        vram_hint="от 4 ГБ VRAM; есть аварийное уменьшение области при OOM",
        license_note="Перезалив сообщества (оригинальный источник не установлен). Проверьте условия перед использованием.",
    ),
    ModelSpec(
        id="brush-unet-0.4-896",
        kind="brush",
        title="U-Net маски текста (brush 0.4-896)",
        description="TorchScript-модель маски штрихов для точечного клина. Необязательна: по умолчанию работает эвристика OpenCV.",
        repo_id="TomorrowDay/standard-scanlate-brush-unet",
        filename="0.4-896.pt",
        destination="brush/0.4-896.pt",
        required=False,
        auto_download=True,
        size_hint="~98 МБ",
        vram_hint="от 2 ГБ VRAM",
        license_note="Авторская модель Standard Scanlate (TomorrowDay).",
    ),
    ModelSpec(
        id="manga-ocr-base",
        kind="ocr",
        title="Manga OCR Base (по умолчанию)",
        description="Стандартный японский OCR. Скачивается в кэш HuggingFace внутри models/cache/huggingface и далее работает офлайн.",
        repo_id="kha-white/manga-ocr-base",
        required=True,
        auto_download=True,
        download_mode="hf_cache",
        size_hint="~450 МБ",
        vram_hint="от 2 ГБ VRAM; на CPU заметно медленнее",
        license_note="Лицензия репозитория kha-white/manga-ocr-base.",
    ),
    ModelSpec(
        id="hayai-ocr-v2.7-supernova",
        kind="ocr",
        title="Hayai OCR v2.7 Supernova (опционально)",
        description="Дополнительная OCR-модель с собственным кодом (trust_remote_code). Требует много VRAM.",
        repo_id="JustANormalTinkerer/hayai-ocr-v2.7-supernova",
        destination="ocr/hayai-ocr-v2.7-supernova",
        download_mode="dir",
        required=False,
        auto_download=True,
        size_hint="~650 МБ",
        vram_hint="рекомендуется от 8 ГБ VRAM",
        license_note="Лицензия репозитория HuggingFace; код модели запускается локально.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
    ModelSpec(
        id="manga-ocr-base-cpt",
        kind="ocr",
        title="Manga OCR Base CPT (опционально)",
        description="Дообученная MangaOCR-совместимая модель.",
        repo_id="muscgab/manga-ocr-base-CPT",
        destination="ocr/manga-ocr-base-CPT",
        download_mode="dir",
        required=False,
        auto_download=True,
        size_hint="~450 МБ",
        vram_hint="от 2 ГБ VRAM",
        license_note="Лицензия репозитория HuggingFace.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
    ModelSpec(
        id="paddleocr-vl-for-manga",
        kind="ocr",
        title="PaddleOCR-VL For Manga (опционально)",
        description="Тяжёлая vision-language OCR-модель с собственным кодом. Требует много VRAM.",
        repo_id="jzhang533/PaddleOCR-VL-For-Manga",
        destination="ocr/PaddleOCR-VL-For-Manga",
        download_mode="dir",
        required=False,
        auto_download=True,
        size_hint="~1.9 ГБ",
        vram_hint="рекомендуется от 12 ГБ VRAM (на старых GPU без bf16 используется fp16)",
        license_note="Лицензия репозитория HuggingFace; код модели запускается локально.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
)

SPECS_BY_ID = {spec.id: spec for spec in MODEL_SPECS}
_download_lock = threading.Lock()


def models_root(base_dir: Path | str | None = None, models_dir: Path | str | None = None) -> Path:
    """Корень папки models с учётом MANGA_MODELS_DIR."""
    if models_dir:
        root = Path(models_dir).expanduser()
        base = Path(base_dir).expanduser() if base_dir else Path.cwd()
    elif os.environ.get("MANGA_MODELS_DIR", "").strip():
        root = Path(os.environ["MANGA_MODELS_DIR"].strip()).expanduser()
        base = Path(base_dir).expanduser() if base_dir else Path.cwd()
    else:
        base = Path(base_dir).expanduser() if base_dir else Path.cwd()
        root = base / "models"
    if not root.is_absolute():
        root = (base / root).resolve()
    return root.resolve()


def _hf_cache_hub(models_base: Path) -> Path:
    return models_base / "cache" / "huggingface" / "hub"


def _spec_target(spec: ModelSpec, models_base: Path) -> Path:
    if spec.download_mode == "file":
        return models_base / (spec.destination or spec.filename or "")
    if spec.download_mode == "dir":
        return models_base / (spec.destination or spec.id)
    repo_folder = "models--" + spec.repo_id.replace("/", "--")
    return _hf_cache_hub(models_base) / repo_folder


def _dir_bytes(path: Path) -> int:
    if not path.exists():
        return 0
    total = 0
    try:
        if path.is_file():
            return path.stat().st_size
        for item in path.rglob("*"):
            if item.is_file():
                try:
                    total += item.stat().st_size
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _ocr_dir_ready(folder: Path) -> tuple[bool, list[str]]:
    missing: list[str] = []
    if not (folder / "config.json").is_file():
        missing.append("config.json")
    has_weights = (
        (folder / "model.safetensors").is_file()
        or (folder / "pytorch_model.bin").is_file()
        or any(folder.glob("model-*.safetensors"))
        or any(folder.glob("*.safetensors"))
        or any(folder.glob("*.bin"))
    )
    if not has_weights:
        missing.append("веса модели (model.safetensors / pytorch_model.bin)")
    return (len(missing) == 0), missing


def model_status(spec: ModelSpec, models_base: Path) -> dict[str, Any]:
    target = _spec_target(spec, models_base)
    installed = False
    partial = False
    missing_files: list[str] = []
    size_bytes = 0

    if spec.download_mode == "file":
        target_file = models_base / (spec.destination or spec.filename or "")
        if target_file.is_file() and target_file.stat().st_size > 0:
            installed = True
            size_bytes = target_file.stat().st_size
        else:
            # Неполные загрузки HF/ручных загрузок.
            partial = bool(
                list(target_file.parent.glob(f"{target_file.name}.*")) if target_file.parent.exists() else []
            )
            if target_file.parent.exists():
                size_bytes = _spec_bytes_partial(target_file)
            missing_files = [spec.filename or target_file.name]
    elif spec.download_mode == "dir":
        folder = target
        if folder.is_dir():
            ready, missing = _ocr_dir_ready(folder)
            installed = ready
            size_bytes = _dir_bytes(folder)
            partial = (not ready) and any(folder.iterdir()) and folder.name != ".gitkeep"
            missing_files = missing if not ready else []
        else:
            missing_files = [spec.destination or spec.id]
    else:
        # Стандартный MangaOCR в кэше HuggingFace: ищем снимок с весами.
        snapshots = target / "snapshots"
        if snapshots.is_dir():
            for snapshot in sorted(snapshots.iterdir(), reverse=True):
                if not snapshot.is_dir():
                    continue
                ready, missing = _ocr_dir_ready(snapshot)
                if ready:
                    installed = True
                    size_bytes = _dir_bytes(snapshot)
                    break
                if any(snapshot.iterdir()):
                    partial = True
                    missing_files = missing
        if not installed and not partial:
            missing_files = ["кэш модели в models/cache/huggingface"]

    if installed:
        status = "ready"
    elif partial:
        status = "partial"
    else:
        status = "missing"

    payload = asdict(spec)
    payload.update(
        {
            "repo_url": spec.repo_url,
            "command": spec.command,
            "path": str(target),
            "installed": installed,
            "status": status,
            "size_bytes": size_bytes,
            "missing_files": missing_files,
            "download_supported": bool(spec.auto_download),
        }
    )
    return payload


def _spec_bytes_partial(target_file: Path) -> int:
    total = 0
    try:
        for item in target_file.parent.glob(f"{target_file.name}*"):
            if item.is_file():
                total += item.stat().st_size
    except OSError:
        pass
    return total


def list_models(
    base_dir: Path | str | None = None,
    *,
    models_dir: Path | str | None = None,
) -> list[dict[str, Any]]:
    models_base = models_root(base_dir, models_dir)
    return [model_status(spec, models_base) for spec in MODEL_SPECS]


def get_model(model_id: str, base_dir: Path | str | None = None, *, models_dir: Path | str | None = None) -> dict[str, Any]:
    spec = SPECS_BY_ID.get(model_id)
    if spec is None:
        raise KeyError(model_id)
    return model_status(spec, models_root(base_dir, models_dir))


def _ensure_hf_env(models_base: Path) -> None:
    hf_home = models_base / "cache" / "huggingface"
    hf_home.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(hf_home))
    os.environ.setdefault("HF_HUB_CACHE", str(hf_home / "hub"))


def download_model(
    model_id: str,
    base_dir: Path | str | None = None,
    *,
    models_dir: Path | str | None = None,
    revision: str | None = None,
) -> dict[str, Any]:
    """Скачивает модель из каталога через huggingface_hub. Возвращает новый статус."""
    spec = SPECS_BY_ID.get(model_id)
    if spec is None:
        raise KeyError(model_id)
    if not spec.auto_download:
        raise ValueError(
            f"Модель '{spec.title}' не поддерживает автоматическую загрузку. {spec.manual_hint}"
        )
    models_base = models_root(base_dir, models_dir)
    models_base.mkdir(parents=True, exist_ok=True)
    _ensure_hf_env(models_base)

    with _download_lock:
        try:
            from huggingface_hub import hf_hub_download, snapshot_download
        except Exception as exc:  # pragma: no cover
            raise RuntimeError(f"Не установлен huggingface_hub: {exc}") from exc

        if spec.download_mode == "file":
            target = models_base / (spec.destination or spec.filename or "")
            target.parent.mkdir(parents=True, exist_ok=True)
            downloaded = hf_hub_download(
                repo_id=spec.repo_id,
                filename=spec.filename,
                local_dir=str(target.parent),
                revision=revision,
            )
            downloaded_path = Path(downloaded)
            if downloaded_path.resolve() != target.resolve() and downloaded_path.is_file():
                target.write_bytes(downloaded_path.read_bytes())
        elif spec.download_mode == "dir":
            target = models_base / (spec.destination or spec.id)
            target.mkdir(parents=True, exist_ok=True)
            snapshot_download(
                repo_id=spec.repo_id,
                local_dir=str(target),
                revision=revision,
            )
        else:
            snapshot_download(
                repo_id=spec.repo_id,
                cache_dir=str(_hf_cache_hub(models_base)),
                revision=revision,
            )

    return model_status(spec, models_base)


def custom_ocr_folders(base_dir: Path | str | None = None, *, models_dir: Path | str | None = None) -> list[str]:
    """Папки моделей OCR, которые пользователь положил вручную и которых нет в каталоге."""
    models_base = models_root(base_dir, models_dir)
    ocr_dir = models_base / "ocr"
    if not ocr_dir.is_dir():
        return []
    known = {
        Path(spec.destination).name
        for spec in MODEL_SPECS
        if spec.download_mode == "dir" and spec.destination
    }
    result = []
    for item in sorted(ocr_dir.iterdir(), key=lambda p: p.name.lower()):
        if item.is_dir() and item.name not in known and not item.name.startswith("."):
            result.append(item.name)
    return result


def required_missing(base_dir: Path | str | None = None, *, models_dir: Path | str | None = None) -> list[dict[str, Any]]:
    return [
        item
        for item in list_models(base_dir, models_dir=models_dir)
        if item["required"] and not item["installed"]
    ]


__all__ = [
    "DOWNLOAD_HINT_CUSTOM_OCR",
    "MODEL_SPECS",
    "ModelSpec",
    "SPECS_BY_ID",
    "custom_ocr_folders",
    "download_model",
    "get_model",
    "list_models",
    "model_status",
    "models_root",
    "required_missing",
]
