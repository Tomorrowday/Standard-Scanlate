"""Каталог ML-моделей Standard Scanlate: статус, пути, ссылки и загрузка.

Модели не входят в git и release-архив. Стандартные файлы с публичных
HuggingFace-репозиториев можно скачать из интерфейса или CLI, а кастомные
OCR-модели с ``trust_remote_code`` пользователь может положить вручную в
``models/ocr/<имя>/`` — каталог покажет статус и точный путь.

Для авторских моделей (детектор баблов и U-Net маски текста) версия не
захардкожена: каталог находит самый свежий ``.pt`` в HuggingFace-репозитории
и использует его, если сеть доступна.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import urllib.request
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Iterable

DOWNLOAD_HINT_CUSTOM_OCR = (
    "Положите папку модели в models/ocr/<имя>/ (config.json + веса + файлы "
    "tokenizer/processor и *.py, если модель требует trust_remote_code). "
    "Можно скачать командой: hf download <repo_id> --local-dir models/ocr/<имя>"
)

DEFAULT_OCR_MODEL_ID = "hayai-ocr-v2.7-supernova"
DEFAULT_DETECTOR_FILENAME = "v3.3.pt"
DEFAULT_BRUSH_FILENAME = "0.4-896.pt"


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
    recommended: bool = False
    # Автоматически выбирать самую свежую версию файла из HF-репозитория.
    versioned: bool = False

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
        title="Детектор баблов (YOLO)",
        description="Основной детектор речевых баблов и текста на странице. Версия выбирается автоматически из HuggingFace-репозитория.",
        repo_id="TomorrowDay/Detect-bubble-on-manga",
        filename=DEFAULT_DETECTOR_FILENAME,
        destination="detect-bubble/v3.3.pt",
        required=True,
        auto_download=True,
        versioned=True,
        size_hint="~113 МБ",
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями (на CPU тоже работает, медленнее)",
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
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями; при нехватке памяти область уменьшается автоматически",
        license_note="Перезалив сообщества (оригинальный источник не установлен). Проверьте условия перед использованием.",
    ),
    ModelSpec(
        id="hayai-ocr-v2.7-supernova",
        kind="ocr",
        title="Hayai OCR v2.7 Supernova (базовая, рекомендуется)",
        description="Базовая рекомендуемая OCR-модель с собственным кодом (trust_remote_code).",
        repo_id="JustANormalTinkerer/hayai-ocr-v2.7-supernova",
        destination="ocr/hayai-ocr-v2.7-supernova",
        download_mode="dir",
        required=True,
        recommended=True,
        auto_download=True,
        size_hint="~650 МБ",
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями",
        license_note="Лицензия репозитория HuggingFace; код модели запускается локально.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
    ModelSpec(
        id="brush-unet-0.4-896",
        kind="brush",
        title="U-Net маски текста (brush)",
        description="TorchScript-модель маски штрихов для точечного клина. Необязательна: по умолчанию работает эвристика OpenCV. Версия выбирается автоматически из HuggingFace-репозитория.",
        repo_id="TomorrowDay/standard-scanlate-brush-unet",
        filename=DEFAULT_BRUSH_FILENAME,
        destination="brush/0.4-896.pt",
        required=False,
        auto_download=True,
        versioned=True,
        size_hint="~98 МБ",
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями",
        license_note="Авторская модель Standard Scanlate (TomorrowDay).",
    ),
    ModelSpec(
        id="manga-ocr-base",
        kind="ocr",
        title="Manga OCR Base (запасная)",
        description="Лёгкий стандартный японский OCR. Скачивается в кэш HuggingFace внутри models/cache/huggingface и далее работает офлайн.",
        repo_id="kha-white/manga-ocr-base",
        required=False,
        auto_download=True,
        download_mode="hf_cache",
        size_hint="~450 МБ",
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями; на CPU заметно медленнее",
        license_note="Лицензия репозитория kha-white/manga-ocr-base.",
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
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями",
        license_note="Лицензия репозитория HuggingFace.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
    ModelSpec(
        id="paddleocr-vl-for-manga",
        kind="ocr",
        title="PaddleOCR-VL For Manga (опционально)",
        description="Тяжёлая vision-language OCR-модель с собственным кодом.",
        repo_id="jzhang533/PaddleOCR-VL-For-Manga",
        destination="ocr/PaddleOCR-VL-For-Manga",
        download_mode="dir",
        required=False,
        auto_download=True,
        size_hint="~1.9 ГБ",
        vram_hint="до ~3.5 ГБ VRAM суммарно с остальными моделями (на старых GPU без bf16 используется fp16)",
        license_note="Лицензия репозитория HuggingFace; код модели запускается локально.",
        manual_hint=DOWNLOAD_HINT_CUSTOM_OCR,
    ),
)

SPECS_BY_ID = {spec.id: spec for spec in MODEL_SPECS}
# Удобные версионно-независимые алиасы для CLI/API.
SPECS_BY_ID.setdefault("detect-bubble", SPECS_BY_ID["detect-bubble-v3.3"])
SPECS_BY_ID.setdefault("brush-unet", SPECS_BY_ID["brush-unet-0.4-896"])
_download_lock = threading.Lock()

_REPO_FILES_CACHE: dict[str, tuple[float, tuple[str, ...] | None]] = {}
_REPO_FILES_TTL = 300.0
_REPO_FILES_FAILURE_TTL = 30.0
_VERSION_PREFIX_RE = re.compile(r"v?(\d+(?:\.\d+)*)", re.IGNORECASE)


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


def model_version_key(filename: str) -> tuple[tuple[int, ...], tuple[int, ...], str]:
    """Ключ сортировки версий файлов вида ``v3.10.pt`` или ``0.4-896.pt``."""
    stem = Path(str(filename)).stem.lower()
    match = re.search(r"v(\d+(?:\.\d+)*)", stem) or _VERSION_PREFIX_RE.match(stem)
    version = (
        tuple(int(part) for part in match.group(1).split("."))
        if match and match.group(1)
        else ()
    )
    numbers = tuple(int(part) for part in re.findall(r"\d+", stem))
    return (version, numbers, stem)


def _filter_model_filenames(kind: str, filenames: Iterable[str]) -> list[str]:
    result: list[str] = []
    for raw in filenames:
        name = str(raw or "").strip()
        if not name or "/" in name or "\\" in name:
            continue
        path = Path(name)
        if path.suffix.lower() != ".pt" or path.name != name or name.startswith("."):
            continue
        if kind == "detector":
            if not re.match(r"^v\d+(?:\.\d+)*\.pt$", name, re.IGNORECASE):
                continue
        result.append(name)
    return result


def pick_latest_model_filename(kind: str, filenames: Iterable[str]) -> str | None:
    candidates = _filter_model_filenames(kind, filenames)
    if not candidates:
        return None
    return max(candidates, key=model_version_key)


def _fetch_hf_repo_files(repo_id: str, *, force: bool = False) -> tuple[str, ...] | None:
    """Список файлов в корне HF-репозитория (None, если сеть недоступна)."""
    if os.environ.get("MANGA_MODEL_VERSION_CHECK", "1").strip().lower() in ("0", "false", "no"):
        return None
    now = time.monotonic()
    cached = _REPO_FILES_CACHE.get(repo_id)
    if cached is not None and not force:
        fetched_at, names = cached
        ttl = _REPO_FILES_TTL if names is not None else _REPO_FILES_FAILURE_TTL
        if now - fetched_at < ttl:
            return names
    url = f"https://huggingface.co/api/models/{repo_id}/tree/main"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Standard-Scanlate"})
        with urllib.request.urlopen(request, timeout=3.0) as response:  # noqa: S310
            payload = json.loads(response.read().decode("utf-8"))
        names: tuple[str, ...] = ()
        if isinstance(payload, list):
            names = tuple(
                str(item.get("path"))
                for item in payload
                if isinstance(item, dict)
                and item.get("type") == "file"
                and item.get("path")
            )
        _REPO_FILES_CACHE[repo_id] = (now, names)
        return names
    except Exception:
        _REPO_FILES_CACHE[repo_id] = (now, None)
        return None


def discover_hf_model_files(repo_id: str, *, force: bool = False) -> list[str]:
    names = _fetch_hf_repo_files(repo_id, force=force)
    return list(names) if names is not None else []


def _dynamic_local_filenames(spec: ModelSpec, models_base: Path) -> list[str]:
    parent = models_base / Path(spec.destination or spec.filename or "").parent
    if not parent.is_dir():
        return []
    try:
        names = [p.name for p in parent.iterdir() if p.is_file() and p.suffix.lower() == ".pt"]
    except OSError:
        return []
    return _filter_model_filenames(spec.kind, names)


def _versioned_title(spec: ModelSpec, filename: str) -> str:
    stem = Path(filename).stem
    if spec.kind == "detector":
        return f"Детектор баблов {stem} (YOLO)" if stem else spec.title
    if spec.kind == "brush":
        return f"U-Net маски текста (brush {stem})" if stem else spec.title
    return spec.title


def resolve_model_spec(
    spec: ModelSpec,
    models_base: Path,
    *,
    refresh_versions: bool = False,
    prefer_remote: bool = True,
) -> ModelSpec:
    """Подставляет актуальную версию файла для versioned-моделей."""
    if not spec.versioned:
        return spec
    local_names = _dynamic_local_filenames(spec, models_base)
    remote_names: list[str] = []
    if prefer_remote:
        fetched = _fetch_hf_repo_files(spec.repo_id, force=refresh_versions)
        if fetched is not None:
            remote_names = _filter_model_filenames(spec.kind, fetched)
    local_latest = pick_latest_model_filename(spec.kind, local_names)
    remote_latest = pick_latest_model_filename(spec.kind, remote_names)
    candidates = [name for name in (local_latest, remote_latest) if name]
    if candidates:
        filename = max(candidates, key=model_version_key)
    else:
        filename = spec.filename or (DEFAULT_DETECTOR_FILENAME if spec.kind == "detector" else DEFAULT_BRUSH_FILENAME)
    parent = Path(spec.destination or spec.filename or filename).parent.as_posix()
    destination = filename if parent in ("", ".") else f"{parent}/{filename}"
    return replace(
        spec,
        filename=filename,
        destination=destination,
        title=_versioned_title(spec, filename),
    )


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
    spec = resolve_model_spec(spec, models_base)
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
    spec = resolve_model_spec(spec, models_base, refresh_versions=spec.versioned)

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


def delete_model(
    model_id: str,
    base_dir: Path | str | None = None,
    *,
    models_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Удаляет скачанные файлы опциональной модели из папки models."""
    spec = SPECS_BY_ID.get(model_id)
    if spec is None:
        raise KeyError(model_id)
    if spec.required:
        raise ValueError(f"Обязательную модель '{spec.title}' нельзя удалить из интерфейса.")
    models_base = models_root(base_dir, models_dir)
    resolved = resolve_model_spec(spec, models_base)
    target = _spec_target(resolved, models_base)
    candidates: list[Path] = []
    if spec.download_mode == "file":
        if spec.versioned:
            parent = target.parent
            if parent.is_dir():
                names = _filter_model_filenames(spec.kind, [p.name for p in parent.iterdir() if p.is_file()])
                candidates.extend(parent / name for name in names)
                for path in parent.iterdir():
                    if path.is_file() and any(path.name.startswith(f"{name}.") for name in names):
                        candidates.append(path)
        else:
            if target.parent.is_dir():
                candidates.extend(
                    p for p in target.parent.glob(f"{target.name}*") if p.is_file()
                )
    elif target.exists():
        candidates.append(target)
    removed_paths: list[str] = []
    removed_files = 0
    removed_bytes = 0
    for path in sorted({p for p in candidates if p.exists()}, key=lambda p: str(p)):
        size = _dir_bytes(path)
        files = 1 if path.is_file() else sum(1 for p in path.rglob("*") if p.is_file())
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError:
            continue
        removed_paths.append(str(path))
        removed_files += files
        removed_bytes += size
    return {
        "removed": bool(removed_paths),
        "files": removed_files,
        "bytes": removed_bytes,
        "paths": removed_paths,
        "model": model_status(spec, models_base),
    }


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
    "DEFAULT_BRUSH_FILENAME",
    "DEFAULT_DETECTOR_FILENAME",
    "DEFAULT_OCR_MODEL_ID",
    "DOWNLOAD_HINT_CUSTOM_OCR",
    "MODEL_SPECS",
    "ModelSpec",
    "SPECS_BY_ID",
    "custom_ocr_folders",
    "delete_model",
    "discover_hf_model_files",
    "download_model",
    "get_model",
    "list_models",
    "model_status",
    "model_version_key",
    "models_root",
    "pick_latest_model_filename",
    "required_missing",
    "resolve_model_spec",
]
