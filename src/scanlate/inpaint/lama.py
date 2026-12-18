"""Загрузка и потокобезопасный вызов TorchScript-модели LaMa.

Здесь нет тяжёлых импортов на уровне модуля (torch импортируется лениво),
чтобы единый backend мог стартовать без загрузки ML-стека.
"""
from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any


def find_lama_model_file(model_dir: Path) -> Path | None:
    """Находит файл весов LaMa в каталоге (сначала по имени *.pt/*.pth)."""
    model_dir = Path(model_dir)
    if not model_dir.is_dir():
        return None
    candidates = sorted(model_dir.glob("*.pt")) + sorted(model_dir.glob("*.pth"))
    if not candidates:
        return None
    for candidate in candidates:
        if "lama" in candidate.name.casefold():
            return candidate
    return candidates[0]


def load_lama_script_model(model_path: str | Path, device: Any) -> Any:
    """Безопасно загружает TorchScript LaMa (в т.ч. из путей с кириллицей).

    Стандартный C++ загрузчик torch не открывает не-ASCII пути Windows,
    поэтому файл читается через Python и передаётся в ``torch.jit.load``
    как буфер.
    """
    import torch

    path = Path(model_path)
    with path.open("rb") as handle:
        buffer = io.BytesIO(handle.read())
    try:
        model = torch.jit.load(buffer, map_location=device)
    finally:
        buffer.close()
    model.eval()
    return model


class AccurateLamaWrapper:
    """Потокобезопасная обёртка над TorchScript LaMa без ресайза.

    Дополняет входные тензоры до кратности 8 (padding), чтобы не замыливать
    арт манги; общий lock защищает от одновременного инференса на устройстве.
    """

    def __init__(self, model: Any, device: Any, lock: threading.Lock) -> None:
        self.model = model
        self.device = device
        self._lock = lock

    def __call__(self, image, mask):
        import numpy as np
        import torch
        import torch.nn.functional as F
        from PIL import Image

        orig_w, orig_h = image.size
        pad_w = (8 - orig_w % 8) % 8
        pad_h = (8 - orig_h % 8) % 8

        img_np = np.array(image.convert("RGB")).astype(np.float32) / 255.0
        mask_np = np.array(mask.convert("L")).astype(np.float32)
        mask_np = (mask_np > 127).astype(np.float32)

        with self._lock:
            img_tensor = torch.from_numpy(img_np).permute(2, 0, 1).unsqueeze(0).to(self.device)
            mask_tensor = torch.from_numpy(mask_np).unsqueeze(0).unsqueeze(0).to(self.device)

            if pad_w > 0 or pad_h > 0:
                pad_mode = "reflect" if (pad_w < orig_w and pad_h < orig_h) else "replicate"
                img_tensor = F.pad(img_tensor, (0, pad_w, 0, pad_h), mode=pad_mode)
                mask_tensor = F.pad(mask_tensor, (0, pad_w, 0, pad_h), mode=pad_mode)

            try:
                with torch.inference_mode():
                    out_tensor = self.model(img_tensor, mask_tensor)
                    out_tensor = out_tensor[:, :, :orig_h, :orig_w]
                    out_np = torch.clamp(out_tensor[0], 0, 1).permute(1, 2, 0).detach().cpu().float().numpy()
                    out_uint8 = (out_np * 255.0).round().astype(np.uint8)
            finally:
                del img_tensor, mask_tensor
                if "out_tensor" in locals():
                    del out_tensor

        return Image.fromarray(out_uint8)


__all__ = [
    "AccurateLamaWrapper",
    "find_lama_model_file",
    "load_lama_script_model",
]
