# services/clean_history.py
# In-memory история клина страницы: компактные дельты изменённых пикселей
# для отката последних шагов по Ctrl+Z без записи полных копий на диск.

from __future__ import annotations

import hashlib
import io
import os
import threading
import time
from collections import OrderedDict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import Deque, Dict, Optional

import numpy as np
from PIL import Image

from scanlate.translator.logger import logger
from scanlate.translator.services.page_service_ops.active_settings import (
    get_active_global_settings,
)

DEFAULT_CLEAN_UNDO_STEPS = 5
MIN_CLEAN_UNDO_STEPS = 0
MAX_CLEAN_UNDO_STEPS = 20

# Глобальный предохранитель от разрастания RAM (например, при пакетном клине главы).
# В обычной работе история остаётся только у текущей открытой страницы.
MAX_HISTORY_PAGES = 4
MAX_HISTORY_BYTES = 64 * 1024 * 1024

_history_lock = threading.RLock()
_histories: "OrderedDict[int, Deque[CleanHistoryStep]]" = OrderedDict()


def normalize_clean_undo_steps(value) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return DEFAULT_CLEAN_UNDO_STEPS
    return max(MIN_CLEAN_UNDO_STEPS, min(MAX_CLEAN_UNDO_STEPS, number))


def _get_undo_steps_limit() -> int:
    try:
        cfg = get_active_global_settings()
        return normalize_clean_undo_steps(
            cfg.get("clean_undo_steps", DEFAULT_CLEAN_UNDO_STEPS)
        )
    except Exception:
        return DEFAULT_CLEAN_UNDO_STEPS


@dataclass(frozen=True)
class CleanImage:
    array: np.ndarray
    mode: str


@dataclass
class CleanBaseline:
    kind: str  # "raw" | "patch"
    image: Optional[CleanImage] = None
    digest: Optional[str] = None


@dataclass
class CleanHistoryStep:
    kind: str  # "patch" | "from_raw"
    mode: str
    shape: tuple
    prev_hash: str
    after_hash: str
    patch: Optional[bytes] = None
    created_at: float = 0.0


@dataclass
class CleanUndoResult:
    status: str  # "restored" | "to_raw" | "empty" | "conflict" | "error"
    error: Optional[str] = None


def load_clean_image(path: str | Path) -> CleanImage:
    """Читает clean-файл как массив без потери режима/alpha-канала."""
    with Image.open(str(path)) as im:
        mode = str(im.mode or "")
        if mode not in ("L", "LA", "RGB", "RGBA"):
            has_alpha = "A" in im.getbands() or "transparency" in im.info
            converted = im.convert("RGBA" if has_alpha else "RGB")
            return CleanImage(array=np.array(converted, dtype=np.uint8), mode=converted.mode)
        arr = np.array(im)
        if arr.dtype != np.uint8:
            has_alpha = "A" in im.getbands() or "transparency" in im.info
            converted = im.convert("RGBA" if has_alpha else "RGB")
            return CleanImage(array=np.array(converted, dtype=np.uint8), mode=converted.mode)
        return CleanImage(array=arr, mode=mode)


def save_clean_image_atomic(path: str | Path, arr: np.ndarray, mode: str) -> None:
    """Атомарно сохраняет восстановленные пиксели в clean-файл."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = f"{str(target)}.tmp.{threading.get_ident()}.undo"
    try:
        Image.fromarray(arr, mode=mode).save(tmp_path, format="PNG")
        os.replace(tmp_path, str(target))
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def _pixel_digest(arr: np.ndarray, mode: str) -> str:
    h = hashlib.sha256()
    h.update(f"{mode}:{arr.shape}:{arr.dtype}".encode("ascii", errors="ignore"))
    h.update(np.ascontiguousarray(arr).tobytes())
    return h.hexdigest()


def _build_patch(old_arr: np.ndarray, new_arr: np.ndarray) -> Optional[bytes]:
    """Собирает компактный патч: маску изменённых пикселей и их старые значения."""
    diff = old_arr != new_arr
    changed = diff.any(axis=2) if diff.ndim == 3 else diff
    if not bool(changed.any()):
        return None

    ys, xs = np.nonzero(changed)
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    x0, x1 = int(xs.min()), int(xs.max()) + 1

    mask_crop = changed[y0:y1, x0:x1]
    old_crop = old_arr[y0:y1, x0:x1]
    old_values = old_crop[mask_crop]
    packed = np.packbits(mask_crop.reshape(-1))

    buf = io.BytesIO()
    np.savez_compressed(
        buf,
        mask=packed,
        mask_shape=np.array(mask_crop.shape, dtype=np.int64),
        offset=np.array([y0, x0], dtype=np.int64),
        old_values=old_values,
    )
    return buf.getvalue()


def _apply_patch(current_arr: np.ndarray, payload: bytes) -> np.ndarray:
    with np.load(io.BytesIO(payload), allow_pickle=False) as data:
        packed = data["mask"]
        mask_shape = tuple(int(v) for v in data["mask_shape"])
        offset = data["offset"]
        old_values = data["old_values"]

    h, w = mask_shape
    mask = np.unpackbits(packed)[: h * w].reshape(h, w).astype(bool)
    y0, x0 = int(offset[0]), int(offset[1])
    out = current_arr.copy()
    region = out[y0 : y0 + h, x0 : x0 + w]
    if region.ndim == 2:
        region[mask] = old_values.reshape(-1)
    else:
        region[mask] = old_values.reshape(-1, region.shape[2])
    return out


def resolve_existing_clean_path(orig_path: str, clean_path: Optional[str]) -> Optional[str]:
    """Возвращает существующий clean-файл, если он относится к текущему источнику."""
    if not clean_path or not os.path.exists(clean_path):
        return None
    try:
        from scanlate.library.paths import clean_path_matches_source

        if not clean_path_matches_source(clean_path, orig_path):
            return None
    except Exception:
        pass
    return str(clean_path)


def capture_clean_baseline(existing_clean_path: Optional[str]) -> CleanBaseline:
    """Снимает базовое состояние до клина (массив в RAM или отметку raw)."""
    if existing_clean_path and os.path.exists(existing_clean_path):
        try:
            image = load_clean_image(existing_clean_path)
            return CleanBaseline(
                kind="patch",
                image=image,
                digest=_pixel_digest(image.array, image.mode),
            )
        except Exception as e:
            logger.warning(f"Не удалось прочитать clean для истории отката {existing_clean_path}: {e}")
    return CleanBaseline(kind="raw")


def _history_bytes_locked() -> int:
    total = 0
    for steps in _histories.values():
        for step in steps:
            if step.patch:
                total += len(step.patch)
    return total


def _enforce_global_limits_locked() -> None:
    while len(_histories) > MAX_HISTORY_PAGES:
        _histories.popitem(last=False)
    while _histories and _history_bytes_locked() > MAX_HISTORY_BYTES:
        _histories.popitem(last=False)


def record_clean_step(
    page_id: int,
    orig_path: str,
    clean_path: Optional[str],
    baseline: CleanBaseline,
) -> bool:
    """Добавляет шаг в RAM-историю страницы после успешного клина."""
    try:
        if not clean_path or not os.path.exists(clean_path):
            return False

        limit = _get_undo_steps_limit()
        if limit <= 0:
            clear_clean_history(page_id)
            return False

        new_image = load_clean_image(clean_path)
        after_hash = _pixel_digest(new_image.array, new_image.mode)

        if baseline.kind == "raw":
            step = CleanHistoryStep(
                kind="from_raw",
                mode=new_image.mode,
                shape=new_image.array.shape,
                prev_hash="",
                after_hash=after_hash,
                patch=None,
                created_at=time.time(),
            )
            with _history_lock:
                _histories[page_id] = deque([step])
                _enforce_global_limits_locked()
            return True

        old_image = baseline.image
        if old_image is None:
            clear_clean_history(page_id)
            return False
        if old_image.mode != new_image.mode or old_image.array.shape != new_image.array.shape:
            logger.warning(
                "История клина сброшена: изменился размер/режим изображения "
                f"({old_image.mode} {old_image.array.shape} -> {new_image.mode} {new_image.array.shape})"
            )
            clear_clean_history(page_id)
            return False

        prev_hash = baseline.digest or _pixel_digest(old_image.array, old_image.mode)
        patch = _build_patch(old_image.array, new_image.array)
        step = CleanHistoryStep(
            kind="patch",
            mode=new_image.mode,
            shape=new_image.array.shape,
            prev_hash=prev_hash,
            after_hash=after_hash,
            patch=patch,
            created_at=time.time(),
        )
        with _history_lock:
            steps = _histories.get(page_id)
            if steps is not None:
                _histories.move_to_end(page_id)
                # Если текущий clean не совпадает с последним известным состоянием,
                # старая цепочка больше не применима — начинаем новую с этого шага.
                if steps and steps[-1].after_hash != prev_hash:
                    steps.clear()
            else:
                steps = deque()
                _histories[page_id] = steps
            steps.append(step)
            while len(steps) > limit:
                steps.popleft()
            _enforce_global_limits_locked()
        return True
    except Exception as e:
        logger.warning(f"Не удалось записать шаг истории клина страницы #{page_id}: {e}")
        return False


def undo_clean_step(page_id: int, clean_path: Optional[str]) -> CleanUndoResult:
    """Откатывает последний шаг клина. Для первого клина возвращает to_raw."""
    with _history_lock:
        steps = _histories.get(page_id)
        if not steps:
            return CleanUndoResult(status="empty")
        step = steps[-1]

    if not clean_path or not os.path.exists(clean_path):
        return CleanUndoResult(
            status="conflict",
            error="Файл клина не найден — откатить шаг невозможно",
        )

    try:
        current = load_clean_image(clean_path)
    except Exception as e:
        return CleanUndoResult(status="error", error=f"Не удалось открыть файл клина: {e}")

    if current.mode != step.mode or current.array.shape != step.shape:
        return CleanUndoResult(
            status="conflict",
            error="Размер или формат файла клина изменился — история отката недоступна",
        )
    if _pixel_digest(current.array, current.mode) != step.after_hash:
        return CleanUndoResult(
            status="conflict",
            error="Файл клина был изменён вне истории отката",
        )

    if step.kind == "from_raw":
        return CleanUndoResult(status="to_raw")

    try:
        if step.patch:
            restored_arr = _apply_patch(current.array, step.patch)
        else:
            restored_arr = current.array
        if _pixel_digest(restored_arr, current.mode) != step.prev_hash:
            return CleanUndoResult(
                status="conflict",
                error="Целостность истории отката нарушена",
            )
        if step.patch:
            save_clean_image_atomic(clean_path, restored_arr, current.mode)
    except Exception as e:
        return CleanUndoResult(status="error", error=f"Не удалось восстановить шаг клина: {e}")

    with _history_lock:
        steps_now = _histories.get(page_id)
        if steps_now and steps_now[-1] is step:
            steps_now.pop()
            if not steps_now:
                _histories.pop(page_id, None)
        else:
            # Файл уже восстановлен, но история изменилась параллельно (не должно
            # случаться при page_clean_lock); не оставляем битую цепочку.
            _histories.pop(page_id, None)
    return CleanUndoResult(status="restored")


def discard_last_clean_step(page_id: int) -> None:
    with _history_lock:
        steps = _histories.get(page_id)
        if not steps:
            return
        steps.pop()
        if not steps:
            _histories.pop(page_id, None)


def clear_clean_history(page_id: int) -> None:
    with _history_lock:
        _histories.pop(page_id, None)


def clear_other_clean_histories(page_id: int) -> None:
    with _history_lock:
        for key in [k for k in _histories.keys() if k != page_id]:
            _histories.pop(key, None)


def clear_all_clean_histories() -> None:
    with _history_lock:
        _histories.clear()


def trim_clean_histories_to_limit(limit: int) -> None:
    normalized = normalize_clean_undo_steps(limit)
    with _history_lock:
        if normalized <= 0:
            _histories.clear()
            return
        for key in list(_histories.keys()):
            steps = _histories[key]
            while len(steps) > normalized:
                steps.popleft()
            if not steps:
                _histories.pop(key, None)
        _enforce_global_limits_locked()


def get_clean_history_depth(page_id: int) -> int:
    with _history_lock:
        steps = _histories.get(page_id)
        return len(steps) if steps else 0
