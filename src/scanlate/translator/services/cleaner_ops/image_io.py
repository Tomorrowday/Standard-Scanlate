# services/cleaner_ops/image_io.py
# Безопасное чтение/сохранение изображений с Unicode-путями и геометрия бабла

import io
import os
import threading
from dataclasses import dataclass
from typing import Optional, Tuple
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
from scanlate.translator.logger import logger


@dataclass
class ImageChannelLayout:
    """Исходная раскладка каналов скана, которую нужно сохранить в clean-файле."""

    grayscale: bool = False
    alpha: Optional[np.ndarray] = None


def probe_image_channel_layout(image_path: str) -> ImageChannelLayout:
    """Определяет, является ли файл градацией серого (1 канал)."""
    try:
        with Image.open(str(image_path)) as im:
            mode = str(im.mode or "").upper()
            grayscale = mode in ("1", "L", "I", "F", "I;16", "I;16B", "I;16L")
            return ImageChannelLayout(grayscale=grayscale)
    except Exception as e:
        logger.debug(f"Не удалось определить цветовой режим {image_path}: {e}")
        return ImageChannelLayout()


def _extract_alpha(image_path: str) -> Optional[np.ndarray]:
    try:
        with Image.open(str(image_path)) as im:
            if "A" in im.getbands():
                return np.array(im.getchannel("A"), dtype=np.uint8)
            if "transparency" in im.info:
                return np.array(im.convert("RGBA").getchannel("A"), dtype=np.uint8)
    except Exception as e:
        logger.debug(f"Не удалось прочитать alpha-канал {image_path}: {e}")
    return None


def load_image_cv2(image_path: str) -> np.ndarray:
    """Безопасное чтение изображений с любыми символами в пути (русские, японские, иероглифы)."""
    try:
        data = np.fromfile(str(image_path), dtype=np.uint8)
        if data.size > 0:
            img = cv2.imdecode(data, cv2.IMREAD_COLOR)
            if img is not None:
                return img
    except Exception as e:
        logger.debug(f"np.fromfile не смог открыть {image_path}: {e}")

    pil_img = Image.open(image_path).convert("RGB")
    rgb_arr = np.array(pil_img)
    return cv2.cvtColor(rgb_arr, cv2.COLOR_RGB2BGR)


def load_image_cv2_with_layout(image_path: str) -> Tuple[np.ndarray, ImageChannelLayout]:
    """Читает изображение как BGR для обработки + запоминает исходные каналы/alpha."""
    layout = probe_image_channel_layout(image_path)
    layout.alpha = _extract_alpha(image_path)
    return load_image_cv2(image_path), layout


def save_image_cv2(
    image_path: str,
    img: np.ndarray,
    layout: Optional[ImageChannelLayout] = None,
) -> bool:
    """Безопасное сохранение изображения на Windows с не-ASCII символами в пути.

    Если передан ``layout`` от исходного скана, сохраняет ту же раскладку каналов:
    градация серого остаётся одноканальной (mode L), цветной скан остаётся RGB/BGR,
    alpha-канал (если был в исходнике) не теряется.
    """
    tmp_path = f"{image_path}.tmp.{threading.get_ident()}"
    try:
        Path(image_path).parent.mkdir(parents=True, exist_ok=True)
        ext = os.path.splitext(image_path)[1].lower()
        if not ext:
            ext = ".png"

        out = img
        if layout is not None:
            if layout.grayscale:
                if out.ndim == 3:
                    out = cv2.cvtColor(
                        out,
                        cv2.COLOR_BGRA2GRAY if out.shape[2] == 4 else cv2.COLOR_BGR2GRAY,
                    )
            elif out.ndim == 2:
                out = cv2.cvtColor(out, cv2.COLOR_GRAY2BGR)

            if layout.alpha is not None and out.shape[:2] == layout.alpha.shape[:2]:
                if out.ndim == 2:
                    # OpenCV не умеет кодировать 2-канальный PNG — пишем через PIL.
                    la = np.dstack([out, layout.alpha])
                    buf = io.BytesIO()
                    Image.fromarray(la, mode="LA").save(buf, format="PNG")
                    encoded_bytes = buf.getvalue()
                    with open(tmp_path, "wb") as f:
                        f.write(encoded_bytes)
                    os.replace(tmp_path, image_path)
                    return True
                if out.shape[2] == 3:
                    out = np.dstack([out, layout.alpha])

        success, encoded = cv2.imencode(ext, out)
        if success:
            # Пишем во временный файл и атомарно подменяем: параллельный
            # GET /clean-image не прочитает обрезанный PNG, а сбой записи
            # не уничтожит предыдущий скан.
            with open(tmp_path, "wb") as f:
                f.write(encoded)
            os.replace(tmp_path, image_path)
            return True
        logger.error(f"imencode завершился с ошибкой для {image_path}")
    except Exception as e:
        logger.error(f"Ошибка сохранения изображения {image_path}: {e}")
    finally:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
    return False


def is_patch_monochrome(patch_bgr: np.ndarray, threshold: float = 6.0) -> bool:
    if patch_bgr.size == 0:
        return True
    b = patch_bgr[:, :, 0].astype(np.int16)
    g = patch_bgr[:, :, 1].astype(np.int16)
    r = patch_bgr[:, :, 2].astype(np.int16)
    diff = np.maximum(np.abs(b - g), np.maximum(np.abs(b - r), np.abs(g - r)))
    return float(np.mean(diff)) < threshold


def get_box_geometry(image_np: np.ndarray, box: dict) -> Tuple[float, float, int, int, float, str]:
    img_h, img_w = image_np.shape[:2]
    cx = (box["x"] + box["width"] / 2.0) * img_w
    cy = (box["y"] + box["height"] / 2.0) * img_h
    bw = max(4, int(box["width"] * img_w))
    bh = max(4, int(box["height"] * img_h))
    rot = float(box.get("rotation", 0.0) or 0.0)
    return cx, cy, bw, bh, rot, "rect"
