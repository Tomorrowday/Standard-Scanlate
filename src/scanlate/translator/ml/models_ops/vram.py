# ml/models_ops/vram.py
# Определение устройства (CUDA/CPU) и освобождение видеопамяти PyTorch

import gc

from scanlate.core.device import clear_cuda_cache, cuda_is_available, get_device


def _get_device():
    """Определяет доступное устройство (CUDA или CPU) с учётом MANGA_DEVICE."""
    return get_device()


def release_vram() -> dict:
    """Принудительно очищает кэш видеопамяти PyTorch и сборщик мусора."""
    vram_before = 0.0
    vram_after = 0.0

    try:
        import torch  # type: ignore

        if cuda_is_available(torch):
            vram_before = torch.cuda.memory_allocated() / (1024 * 1024)

        gc.collect()
        clear_cuda_cache(torch)

        if cuda_is_available(torch):
            vram_after = torch.cuda.memory_allocated() / (1024 * 1024)
    except Exception:
        gc.collect()

    freed = max(0.0, vram_before - vram_after)
    return {
        "vram_before_mb": round(vram_before, 1),
        "vram_after_mb": round(vram_after, 1),
        "freed_mb": round(freed, 1),
    }


__all__ = ["_get_device", "release_vram"]
