import numpy as np
import cv2
import pytest

from scanlate.translator.services.original_font_size import (
    estimate_original_text_metrics_base,
)


def test_original_text_metrics_includes_normalized_ink_box():
    img = np.full((200, 200, 3), 255, np.uint8)
    # Четыре тёмных "глифа" в прямоугольнике x=40..127, y=60..100.
    for i in range(4):
        x = 40 + i * 25
        cv2.rectangle(img, (x, 60), (x + 12, 100), (0, 0, 0), -1)

    metrics = estimate_original_text_metrics_base(
        img,
        {"x": 0.0, "y": 0.0, "width": 1.0, "height": 1.0, "rotation": 0.0},
        class_id=2,
    )

    assert metrics is not None
    assert metrics["font_size"] > 0
    ink = metrics["ink_box"]
    assert ink is not None
    x, y, w, h = ink
    assert x == pytest.approx(0.2, abs=0.01)
    assert y == pytest.approx(0.3, abs=0.01)
    assert w == pytest.approx(0.44, abs=0.02)
    assert h == pytest.approx(0.21, abs=0.02)


def test_original_text_metrics_none_on_blank_page():
    img = np.full((120, 120, 3), 255, np.uint8)
    metrics = estimate_original_text_metrics_base(
        img,
        {"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8, "rotation": 0.0},
        class_id=0,
        brush_model="opencv",
    )
    assert metrics is None
