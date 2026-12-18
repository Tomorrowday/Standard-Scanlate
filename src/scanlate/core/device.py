"""Единый выбор устройства для ML-модулей (NVIDIA CUDA или CPU).

Платформа проекта — Windows + NVIDIA, но приложение должно оставаться
работоспособным на машине без GPU или с проблемной CUDA-установкой:
  * ``MANGA_DEVICE=auto`` (по умолчанию) — CUDA, если доступна, иначе CPU;
  * ``MANGA_DEVICE=cpu`` — принудительный CPU;
  * ``MANGA_DEVICE=cuda`` — принудительный CUDA (если недоступна — CPU с warning);
  * ``MANGA_CUDA_DEVICE`` — индекс GPU (по умолчанию 0).
"""
from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger(__name__)

_VALID_MODES = {"auto", "cuda", "cpu"}


def _normalize_mode(value: str | None) -> str:
    mode = (value or "auto").strip().lower()
    return mode if mode in _VALID_MODES else "auto"


def cuda_device_index() -> int:
    raw = (os.environ.get("MANGA_CUDA_DEVICE") or "0").strip()
    try:
        return max(0, int(raw))
    except ValueError:
        return 0


def device_mode() -> str:
    return _normalize_mode(os.environ.get("MANGA_DEVICE"))


def cuda_is_available(torch_module: Any = None) -> bool:
    try:
        torch = torch_module
        if torch is None:
            import torch  # type: ignore

        return bool(torch.cuda.is_available() and torch.cuda.device_count() > 0)
    except Exception:  # pragma: no cover - depends on environment
        return False


def get_device(torch_module: Any = None) -> Any:
    """Возвращает ``torch.device`` с учётом MANGA_DEVICE / MANGA_CUDA_DEVICE."""
    mode = device_mode()
    try:
        torch = torch_module
        if torch is None:
            import torch  # type: ignore
    except Exception:  # pragma: no cover - torch is a hard dependency in practice
        raise

    if mode == "cpu":
        return torch.device("cpu")

    if cuda_is_available(torch):
        index = cuda_device_index()
        if index >= torch.cuda.device_count():
            logger.warning(
                "MANGA_CUDA_DEVICE=%s вне диапазона (доступно GPU: %s), использую 0",
                index,
                torch.cuda.device_count(),
            )
            index = 0
        return torch.device(f"cuda:{index}")

    if mode == "cuda":
        logger.warning("MANGA_DEVICE=cuda, но CUDA недоступна — используется CPU")
    return torch.device("cpu")


def clear_cuda_cache(torch_module: Any = None) -> None:
    """Очищает кэш CUDA, если CUDA доступна (безопасно на CPU-машинах)."""
    try:
        torch = torch_module
        if torch is None:
            import torch  # type: ignore

        if cuda_is_available(torch):
            torch.cuda.empty_cache()
    except Exception:  # pragma: no cover
        pass


def synchronize_if_cuda(device: Any) -> None:
    try:
        if getattr(device, "type", str(device).split(":")[0]) == "cuda":
            import torch  # type: ignore

            torch.cuda.synchronize()
    except Exception:  # pragma: no cover
        pass


def system_info() -> dict[str, Any]:
    """Сводка о железе и PyTorch для диагностики в интерфейсе."""
    info: dict[str, Any] = {
        "platform": os.name,
        "device_mode": device_mode(),
        "cuda_device_index": cuda_device_index(),
        "torch_version": None,
        "torch_cuda_version": None,
        "cuda_available": False,
        "gpu_count": 0,
        "gpu_name": None,
        "gpu_vram_total_mb": None,
        "gpu_vram_free_mb": None,
        "gpu_compute_capability": None,
        "bfloat16_supported": False,
        "selected_device": "cpu",
        "error": None,
    }
    try:
        import torch  # type: ignore

        info["torch_version"] = torch.__version__
        info["torch_cuda_version"] = torch.version.cuda
        info["cuda_available"] = cuda_is_available(torch)
        info["gpu_count"] = int(torch.cuda.device_count()) if info["cuda_available"] else 0
        if info["cuda_available"]:
            index = cuda_device_index()
            if index >= info["gpu_count"]:
                index = 0
            props = torch.cuda.get_device_properties(index)
            info["gpu_name"] = props.name
            info["gpu_vram_total_mb"] = round(props.total_memory / (1024 * 1024), 1)
            info["gpu_compute_capability"] = f"{props.major}.{props.minor}"
            try:
                free, _total = torch.cuda.mem_get_info(index)
                info["gpu_vram_free_mb"] = round(free / (1024 * 1024), 1)
            except Exception:
                pass
            try:
                info["bfloat16_supported"] = bool(torch.cuda.is_bf16_supported())
            except Exception:
                pass
        info["selected_device"] = str(get_device(torch))
    except Exception as exc:  # pragma: no cover - depends on environment
        info["error"] = f"Не удалось получить данные PyTorch: {exc}"
        info["selected_device"] = "cpu"
    return info


__all__ = [
    "clear_cuda_cache",
    "cuda_device_index",
    "cuda_is_available",
    "device_mode",
    "get_device",
    "synchronize_if_cuda",
    "system_info",
]
