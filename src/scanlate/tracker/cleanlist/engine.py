from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from scanlate.core.gpu import GPU_LOCK
from scanlate.inpaint import find_lama_model_file, load_lama_script_model

# Совместимый алиас прежнего имени: веса LaMa ищутся общим модулем scanlate.inpaint.
find_model_file = find_lama_model_file


class EngineError(Exception):
    """Model loading / inference error with a user-facing message."""


def _dilate_bool_square(mask: np.ndarray, radius: int) -> np.ndarray:
    """Separable binary dilation with a (2r+1) square, numpy only."""
    if radius <= 0:
        return mask
    horizontal = mask.copy()
    for shift in range(1, radius + 1):
        horizontal[:, shift:] |= mask[:, :-shift]
        horizontal[:, :-shift] |= mask[:, shift:]
    vertical = horizontal.copy()
    for shift in range(1, radius + 1):
        vertical[shift:, :] |= horizontal[:-shift, :]
        vertical[:-shift, :] |= horizontal[shift:, :]
    return vertical


def _label_components(binary: np.ndarray) -> tuple[np.ndarray, int]:
    """8-connected component labeling for a small boolean grid."""
    height, width = binary.shape
    labels = np.zeros((height, width), dtype=np.int32)
    flat = binary.ravel()
    label_flat = labels.ravel()
    count = 0
    for start in np.flatnonzero(flat):
        if label_flat[start] != 0:
            continue
        count += 1
        label_flat[start] = count
        stack = [int(start)]
        while stack:
            index = stack.pop()
            y, x = divmod(index, width)
            for ny in range(max(0, y - 1), min(height, y + 2)):
                base = ny * width
                for nx in range(max(0, x - 1), min(width, x + 2)):
                    neighbour = base + nx
                    if flat[neighbour] and label_flat[neighbour] == 0:
                        label_flat[neighbour] = count
                        stack.append(neighbour)
    return labels, count


def _find_mask_clusters(mask_np: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Group mask pixels into nearby clusters and return their exact bboxes.

    Strokes closer than ~96 px are merged, like brush_cleaner in manga_translator.
    Clustering runs on a coarse grid so it stays fast and dependency-free.
    """
    if not mask_np.any():
        return []
    height, width = mask_np.shape
    factor = 8
    grid_h = (height + factor - 1) // factor
    grid_w = (width + factor - 1) // factor
    pad_h = grid_h * factor - height
    pad_w = grid_w * factor - width
    padded = np.pad(mask_np, ((0, pad_h), (0, pad_w)), mode="constant", constant_values=False)
    coarse = padded.reshape(grid_h, factor, grid_w, factor).any(axis=(1, 3))

    # A 95x95 brush dilation merges gaps up to ~94 px; on the coarse grid 6 cells
    # equal 48 px on each side.
    radius = max(1, int(math.ceil(48 / factor)))
    close = _dilate_bool_square(coarse, radius)
    labels, count = _label_components(close)

    clusters: list[tuple[int, int, int, int]] = []
    for label in range(1, count + 1):
        cy, cx = np.nonzero(labels == label)
        if cy.size == 0:
            continue
        gy0, gy1 = int(cy.min()), int(cy.max())
        gx0, gx1 = int(cx.min()), int(cx.max())
        y0 = gy0 * factor
        y1 = min(height, (gy1 + 1) * factor)
        x0 = gx0 * factor
        x1 = min(width, (gx1 + 1) * factor)

        sub_labels = labels[gy0:gy1 + 1, gx0:gx1 + 1]
        sub_up = np.repeat(np.repeat(sub_labels, factor, axis=0), factor, axis=1)
        sub_up = sub_up[:y1 - y0, :x1 - x0]
        sub_mask = mask_np[y0:y1, x0:x1] & (sub_up == label)
        ys, xs = np.nonzero(sub_mask)
        if ys.size == 0:
            continue
        clusters.append((
            x0 + int(xs.min()),
            y0 + int(ys.min()),
            x0 + int(xs.max()) + 1,
            y0 + int(ys.max()) + 1,
        ))
    return clusters


def _axis_crop(
    limit_lo: int,
    limit_hi: int,
    box_lo: int,
    box_hi: int,
    context_px: int,
    min_side: int,
    max_side: int,
) -> tuple[int, int]:
    """Pick a crop range around [box_lo, box_hi], keeping at least min_side px
    when the page allows it and never exceeding max_side unless the mask itself
    is larger."""
    size = max(1, box_hi - box_lo)
    available = limit_hi - limit_lo
    wanted_pad = max(int(context_px), (min_side - size + 1) // 2)
    desired = size + 2 * wanted_pad
    cap = min(available, max(int(max_side), size))
    crop_size = max(min(desired, cap), min(size, available))
    start = (box_lo + box_hi) // 2 - crop_size // 2
    start = max(limit_lo, min(limit_hi - crop_size, start))
    return start, start + crop_size


def _is_monochrome(rgb: np.ndarray, threshold: float = 6.0) -> bool:
    if rgb.size == 0:
        return True
    r = rgb[:, :, 0].astype(np.int16)
    g = rgb[:, :, 1].astype(np.int16)
    b = rgb[:, :, 2].astype(np.int16)
    diff = np.maximum(np.abs(r - g), np.maximum(np.abs(r - b), np.abs(g - b)))
    return float(np.mean(diff)) < threshold


def _to_monochrome(rgb: np.ndarray) -> np.ndarray:
    gray = np.rint(
        rgb[:, :, 0].astype(np.float32) * 0.299
        + rgb[:, :, 1].astype(np.float32) * 0.587
        + rgb[:, :, 2].astype(np.float32) * 0.114
    )
    gray = np.clip(gray, 0, 255).astype(np.uint8)
    return np.repeat(gray[:, :, None], 3, axis=2)


def _feather_alpha(mask_bool: np.ndarray) -> np.ndarray:
    """Alpha for blending inside the mask only.

    The outer boundary fades smoothly, while every pixel outside the original
    mask stays exactly 0 so untouched artwork remains bit-identical.
    """
    mask_f = mask_bool.astype(np.float32)
    mask_img = Image.fromarray(mask_bool.astype(np.uint8) * 255, mode="L")
    blurred = np.asarray(mask_img.filter(ImageFilter.GaussianBlur(radius=1.2)), dtype=np.float32) / 255.0
    alpha = np.minimum(mask_f, blurred)

    # Fully replace the interior (erode by 1 px with a 3x3 square).
    interior = mask_bool.copy()
    interior[1:, :] &= mask_bool[:-1, :]
    interior[:-1, :] &= mask_bool[1:, :]
    interior[:, 1:] &= mask_bool[:, :-1]
    interior[:, :-1] &= mask_bool[:, 1:]
    alpha[interior] = 1.0
    alpha[~mask_bool] = 0.0
    return alpha


class InpaintEngine:
    """LaMa inpainting wrapper.

    Mask pixels are grouped into nearby clusters. Each cluster gets its own
    crop with a context margin around it, so distant watermark areas on the
    same page never inflate the crop or force a lossy downscale. The model
    output is blended back only inside the mask.
    """

    MIN_CROP = 512
    CLUSTER_MERGE_RADIUS = 48

    def __init__(self, model_dir: Path) -> None:
        self.model: Any = None
        self.torch: Any = None
        self.model_path: Path | None = find_model_file(model_dir)
        self.device = "cpu"
        self.device_name = "CPU"
        self.status = "idle"
        self.error: str | None = None
        self.torch_version: str | None = None
        self.cuda_available = False
        self._preferred_device = "cpu"
        self.load_seconds: float | None = None
        # Общий GPU-lock процесса: ретушь не работает одновременно с апскейлером
        # и ML-инференсом переводчика.
        self._lock = GPU_LOCK
        self._load_lock = threading.Lock()
        self._load_started = False
        self.last_run: dict[str, Any] | None = None

    def start_background_load(self) -> None:
        """Один раз запускает фоновую загрузку весов (лениво, при первом обращении UI)."""
        with self._load_lock:
            if self._load_started:
                return
            self._load_started = True
            self.status = "loading"
        thread = threading.Thread(target=self.load, name="cleanlist-model-loader", daemon=True)
        thread.start()

    # ------------------------------------------------------------------ lifecycle
    def load(self) -> None:
        self.status = "loading"
        self.error = None
        try:
            import torch  # type: ignore

            self.torch = torch
            self.torch_version = torch.__version__
            from scanlate.core.device import get_device

            self.cuda_available = bool(torch.cuda.is_available())
            selected_device = get_device(torch)
            self._preferred_device = str(selected_device)
        except Exception as exc:  # pragma: no cover - depends on environment
            self.status = "error"
            self.error = f"PyTorch не установлен или не загружается: {exc}"
            return
        if self.model_path is None or not self.model_path.is_file():
            self.status = "error"
            self.error = "В папке models/clean-lama не найдена модель LaMa (.pt)."
            return
        started = time.perf_counter()
        torch.set_grad_enabled(False)
        if self.cuda_available and self._preferred_device.startswith("cuda"):
            try:
                torch.backends.cudnn.benchmark = True
            except Exception:
                pass
        # Загрузка и прогрев тоже занимают GPU: держим общий GPU-lock,
        # чтобы не пересечься с апскейлером или переводчиком.
        with self._lock:
            try:
                self._load_model_on(self._preferred_device)
            except Exception as first_exc:
                if self.cuda_available and self._preferred_device.startswith("cuda"):
                    # A broken CUDA install should not make the app unusable.
                    try:
                        torch.cuda.empty_cache()
                        self._load_model_on("cpu")
                    except Exception as exc:
                        self.status = "error"
                        self.error = f"Не удалось загрузить модель: {exc}"
                        self.model = None
                        return
                else:
                    self.status = "error"
                    self.error = f"Не удалось загрузить модель: {first_exc}"
                    self.model = None
                    return
            try:
                self._warmup()
            except Exception:
                # Warm-up is an optimization only; inference will report real errors.
                pass
        self.load_seconds = round(time.perf_counter() - started, 2)
        self.status = "ready"

    def _load_model_on(self, device: str) -> None:
        torch = self.torch
        assert torch is not None and self.model_path is not None
        # Общая загрузка LaMa из scanlate.inpaint (безопасна для не-ASCII путей).
        model = load_lama_script_model(self.model_path, device)
        self.model = model
        self.device = device
        if str(device).startswith("cuda"):
            index = torch.device(device).index or 0
            self.device_name = torch.cuda.get_device_name(index)
        else:
            self.device_name = "CPU"
            try:
                torch.set_num_threads(max(1, min(8, (torch.get_num_threads() or 4))))
            except Exception:
                pass

    def _warmup(self) -> None:
        torch = self.torch
        assert torch is not None and self.model is not None
        size = 512
        img = torch.zeros((1, 3, size, size), dtype=torch.float32, device=self.device)
        mask = torch.zeros((1, 1, size, size), dtype=torch.float32, device=self.device)
        with torch.inference_mode():
            self.model(img, mask)
        if str(self.device).startswith("cuda"):
            torch.cuda.synchronize()

    def info(self) -> dict[str, Any]:
        return {
            "status": self.status if self.status != "idle" else "loading",
            "error": self.error,
            "device": self.device,
            "device_name": self.device_name,
            "cuda_available": self.cuda_available,
            "model_name": self.model_path.name if self.model_path else None,
            "torch_version": self.torch_version,
            "load_seconds": self.load_seconds,
        }

    # ------------------------------------------------------------------ inference
    def _inpaint_crop(
        self,
        crop_rgb: np.ndarray,
        crop_mask: np.ndarray,
        max_side: int,
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Run LaMa on one masked crop and return uint8 RGB at crop size."""
        torch = self.torch
        assert torch is not None and self.model is not None
        crop_h, crop_w = crop_mask.shape
        longest = max(crop_w, crop_h)
        resized = longest > max_side

        if resized:
            scale = max_side / float(longest)
            work_w = max(8, int(round(crop_w * scale)))
            work_h = max(8, int(round(crop_h * scale)))
            work_img = np.asarray(
                Image.fromarray(crop_rgb).resize((work_w, work_h), Image.Resampling.LANCZOS),
                dtype=np.uint8,
            )
            work_mask = np.asarray(
                Image.fromarray(crop_mask.astype(np.uint8) * 255, mode="L").resize(
                    (work_w, work_h), Image.Resampling.NEAREST
                ),
                dtype=np.uint8,
            ) > 127
        else:
            work_w, work_h = crop_w, crop_h
            work_img = crop_rgb
            work_mask = crop_mask

        # Dilate the hole slightly for the network: it must not see the edges of
        # the watermark while reconstructing the surroundings. The paste below
        # still uses the original mask, so pixels outside it stay untouched.
        model_mask = _dilate_bool_square(work_mask, 1).astype(np.float32)

        # LaMa's FFC generator needs dimensions divisible by 8.
        pad_h = (-work_h) % 8
        pad_w = (-work_w) % 8
        if pad_h or pad_w:
            can_reflect = work_h > pad_h and work_w > pad_w and min(work_h, work_w) > 1
            img_mode = "reflect" if can_reflect else "edge"
            padded_img = np.pad(work_img, ((0, pad_h), (0, pad_w), (0, 0)), mode=img_mode)
            if can_reflect:
                padded_mask = np.pad(model_mask, ((0, pad_h), (0, pad_w)), mode="reflect")
            else:
                padded_mask = np.pad(model_mask, ((0, pad_h), (0, pad_w)), mode="constant", constant_values=0.0)
        else:
            padded_img = work_img
            padded_mask = model_mask

        img_t = torch.from_numpy(np.ascontiguousarray(padded_img, dtype=np.float32) / 255.0)
        img_t = img_t.permute(2, 0, 1).unsqueeze(0).to(self.device)
        mask_t = torch.from_numpy(np.ascontiguousarray(padded_mask, dtype=np.float32)).unsqueeze(0).unsqueeze(0).to(self.device)

        with self._lock:
            try:
                with torch.inference_mode():
                    output = self.model(img_t, mask_t)
                    if isinstance(output, (tuple, list)):
                        output = output[0]
                    if str(self.device).startswith("cuda"):
                        torch.cuda.synchronize()
                    out_np = output[0].detach().float().cpu().permute(1, 2, 0).numpy()
            except RuntimeError as exc:
                if str(self.device).startswith("cuda") and "out of memory" in str(exc).casefold():
                    try:
                        torch.cuda.empty_cache()
                    except Exception:
                        pass
                    raise EngineError("Недостаточно видеопамяти для обработки этой области. Уменьшите область маски или размер контекста.") from exc
                raise EngineError(f"Ошибка инференса модели: {exc}") from exc
            finally:
                del img_t, mask_t
                if "output" in locals():
                    del output

        out_np = np.clip(out_np[:work_h, :work_w], 0.0, 1.0)
        out_u8 = np.rint(out_np * 255.0).astype(np.uint8)
        if resized:
            out_u8 = np.asarray(
                Image.fromarray(out_u8).resize((crop_w, crop_h), Image.Resampling.LANCZOS),
                dtype=np.uint8,
            )
        if _is_monochrome(crop_rgb):
            out_u8 = _to_monochrome(out_u8)
        meta = {
            "work_size": [work_w, work_h],
            "resized": resized,
        }
        return out_u8, meta

    def inpaint(
        self,
        image: Image.Image,
        mask: Image.Image,
        context_px: int = 128,
        max_side: int = 1600,
    ) -> Image.Image:
        """Inpaint the masked pixels of an RGB page.

        `mask` is an 'L' image where anything > 127 is replaced. Returns a new RGB image
        of the same size; pixels outside the mask are copied from the source untouched.
        """
        torch = self.torch
        if self.status != "ready" or self.model is None or torch is None:
            raise EngineError(self.error or "Модель ещё не готова.")
        if image.mode != "RGB":
            image = image.convert("RGB")
        img_np = np.asarray(image, dtype=np.uint8)
        height, width = img_np.shape[:2]
        mask_np = np.asarray(mask.convert("L"), dtype=np.uint8) > 127
        if mask_np.shape != (height, width):
            mask_np = np.asarray(mask.convert("L").resize((width, height), Image.Resampling.NEAREST), dtype=np.uint8) > 127
        if not mask_np.any():
            return image.copy()

        clusters = _find_mask_clusters(mask_np)
        if not clusters:
            return image.copy()

        result_np = img_np.copy()
        started = time.perf_counter()
        crops_info: list[dict[str, Any]] = []
        for bx0, by0, bx1, by1 in clusters:
            left, right = _axis_crop(0, width, bx0, bx1, context_px, self.MIN_CROP, max_side)
            top, bottom = _axis_crop(0, height, by0, by1, context_px, self.MIN_CROP, max_side)
            crop_rgb = img_np[top:bottom, left:right]
            crop_mask = mask_np[top:bottom, left:right]

            inpainted, meta = self._inpaint_crop(crop_rgb, crop_mask, max_side)
            alpha = _feather_alpha(crop_mask)

            roi_orig = crop_rgb.astype(np.float32)
            blended = roi_orig * (1.0 - alpha[..., None]) + inpainted.astype(np.float32) * alpha[..., None]
            blended_u8 = np.rint(np.clip(blended, 0.0, 255.0)).astype(np.uint8)
            blended_u8[~crop_mask] = crop_rgb[~crop_mask]
            result_np[top:bottom, left:right] = blended_u8
            crops_info.append({
                "crop": [left, top, right, bottom],
                "work_size": meta["work_size"],
                "resized": meta["resized"],
            })

        elapsed = time.perf_counter() - started
        self.last_run = {
            "crops": crops_info,
            "clusters": len(crops_info),
            "seconds": round(elapsed, 4),
        }
        return Image.fromarray(result_np, mode="RGB")
