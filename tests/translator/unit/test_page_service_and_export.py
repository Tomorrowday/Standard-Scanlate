# tests/unit/test_page_service_and_export.py
# Сохранение баблов, статусы страницы, клин пустой страницы, формат экспорта и бэкапы клина.

import io
import os

import numpy as np
import pytest
from PIL import Image
from starlette.datastructures import UploadFile
from scanlate.translator.database import db_session, get_db
from scanlate.translator.routers.pages_handlers.clean_page import _undo_last_clean_step_locked
from scanlate.translator.routers.pages_handlers.common import (
    cleanup_other_pages_clean_backups,
)
from scanlate.translator.routers.pages_handlers.translated_export import save_translated_page
from scanlate.translator.services.clean_history import (
    capture_clean_baseline,
    clear_all_clean_histories,
    clear_other_clean_histories,
    get_clean_history_depth,
    load_clean_image,
    record_clean_step,
    save_clean_image_atomic,
    undo_clean_step,
)
from scanlate.translator.schemas import TextBlockItem
from scanlate.translator.services.page_service_ops.active_settings import invalidate_global_settings_cache
from scanlate.translator.services.page_service_ops.clean_page import clean_page_bubbles_service
from scanlate.translator.services.page_service_ops.page_status import resolve_clean_status
from scanlate.translator.services.page_service_ops.save_blocks import save_page_blocks_service

pytestmark = pytest.mark.unit


def _block(block_id: str, **overrides) -> TextBlockItem:
    data = {
        "id": block_id,
        "x": 0.1,
        "y": 0.1,
        "width": 0.3,
        "height": 0.2,
        "rotation": 0.0,
        "jap_text": "",
        "rus_text": "",
        "speaker": "",
        "order_index": 0,
        "font_size": None,
        "font_family": "v_CCFaceFront",
        "is_bold": False,
        "is_italic": False,
        "is_uppercase": False,
        "has_stroke": False,
        "text_color": "black",
        "shape": "rect",
        "padding_mode": "safe",
        "min_hyphens": True,
        "hanging_punctuation": True,
        "status": "new",
    }
    data.update(overrides)
    return TextBlockItem(**data)


def _page_row(page_id: int) -> dict:
    with get_db() as conn:
        return dict(
            conn.execute(
                "SELECT status, clean_path FROM pages WHERE id = ?", (page_id,)
            ).fetchone()
        )


def test_save_blocks_clamps_coordinates_and_normalizes_rotation(make_page):
    page_id = make_page(page_number=1)

    status = save_page_blocks_service(
        page_id,
        [
            _block(
                "b1",
                x=-0.5,
                y=0.99,
                width=2.0,
                height=0.5,
                rotation=190.0,
                rus_text="Перевод",
                class_id=7,
                text_color="red",
                shape="weird",
                padding_mode="weird",
                min_hyphens=False,
                hanging_punctuation=False,
            )
        ],
    )

    assert status == "translated"
    with get_db() as conn:
        row = dict(
            conn.execute(
                "SELECT * FROM text_blocks WHERE id = 'b1'"
            ).fetchone()
        )
    # Баблы можно выносить за пределы страницы: координаты не режутся по [0, 1].
    assert row["x"] == pytest.approx(-0.5)
    assert row["y"] == pytest.approx(0.99)
    assert row["width"] == pytest.approx(2.0)
    assert row["height"] == pytest.approx(0.5)
    assert row["rotation"] == pytest.approx(-170.0)
    assert row["class_id"] == 7
    assert row["text_color"] == "black"
    assert row["shape"] == "rect"
    assert row["padding_mode"] == "auto"
    assert row["min_hyphens"] == 0
    assert row["hanging_punctuation"] == 0

    # Отрицательный угол нормализуется в [-180, 180).
    save_page_blocks_service(page_id, [_block("b2", rotation=-200.0)])
    with get_db() as conn:
        rot = conn.execute("SELECT rotation FROM text_blocks WHERE id = 'b2'").fetchone()[0]
    assert rot == pytest.approx(160.0)

    # Пользовательский HEX-цвет сохраняется, короткая запись нормализуется.
    save_page_blocks_service(
        page_id,
        [
            _block("b3", text_color="#F00", stroke_color="#00FF00"),
            _block("b4", text_color="#12abEF", stroke_color="#123"),
        ],
    )
    with get_db() as conn:
        colors = {
            row["id"]: (row["text_color"], row["stroke_color"])
            for row in conn.execute(
                "SELECT id, text_color, stroke_color FROM text_blocks WHERE id IN ('b3', 'b4')"
            ).fetchall()
        }
    assert colors == {
        "b3": ("#ff0000", "#00ff00"),
        "b4": ("#12abef", "#112233"),
    }

    # Пустая строка сбрасывает цвет обводки на авто (NULL).
    save_page_blocks_service(
        page_id, [_block("b3", text_color="#F00", stroke_color="")]
    )
    with get_db() as conn:
        reset_stroke = conn.execute(
            "SELECT stroke_color FROM text_blocks WHERE id = 'b3'"
        ).fetchone()[0]
    assert reset_stroke is None


def test_save_blocks_persists_and_normalizes_warp(make_page):
    import json

    page_id = make_page(page_number=1)
    save_page_blocks_service(
        page_id,
        [
            _block(
                "w1",
                rus_text="Дуга",
                warp=json.dumps({"preset": "arc", "bend": 150, "distortH": -20, "distortV": 0}),
            )
        ],
    )
    with get_db() as conn:
        raw = conn.execute("SELECT warp FROM text_blocks WHERE id = 'w1'").fetchone()[0]
    assert json.loads(raw) == {
        "preset": "arc",
        "bend": 100.0,
        "distortH": -20.0,
        "distortV": 0.0,
        "flipH": False,
        "flipV": False,
    }

    # Старый клиент не прислал warp (None) — деформация сохраняется.
    save_page_blocks_service(page_id, [_block("w1", rus_text="Дуга")])
    with get_db() as conn:
        preserved = conn.execute("SELECT warp FROM text_blocks WHERE id = 'w1'").fetchone()[0]
    assert json.loads(preserved)["preset"] == "arc"

    # Пустая строка — явный сброс.
    save_page_blocks_service(page_id, [_block("w1", rus_text="Дуга", warp="")])
    with get_db() as conn:
        cleared = conn.execute("SELECT warp FROM text_blocks WHERE id = 'w1'").fetchone()[0]
    assert cleared is None

    # Свободная сетка из 16 точек сохраняется; мусор и неполная сетка игнорируются.
    grid = [[i / 3, (i // 4) / 3] for i in range(16)]
    save_page_blocks_service(
        page_id,
        [
            _block(
                "w2",
                rus_text="Сетка",
                warp=json.dumps({"preset": "custom", "grid": grid}),
            ),
            _block("w3", rus_text="Мусор", warp="{broken"),
            _block(
                "w4",
                rus_text="Неполная",
                warp=json.dumps({"preset": "custom", "grid": grid[:8]}),
            ),
        ],
    )
    with get_db() as conn:
        rows = {
            row["id"]: row["warp"]
            for row in conn.execute("SELECT id, warp FROM text_blocks").fetchall()
        }
    assert json.loads(rows["w2"])["preset"] == "custom"
    assert len(json.loads(rows["w2"])["grid"]) == 16
    assert rows["w3"] is None
    assert rows["w4"] is None

    # Перспектива (4 угла) и отражение сохраняются; битый квад игнорируется.
    quad = [[0, 0], [1, 0], [0.8, 1], [0.2, 1]]
    save_page_blocks_service(
        page_id,
        [
            _block("w5", rus_text="Экран", warp=json.dumps({"preset": "perspective", "quad": quad})),
            _block("w6", rus_text="Флип", warp=json.dumps({"preset": "none", "flipH": True})),
            _block("w7", rus_text="Битый", warp=json.dumps({"preset": "perspective", "quad": quad[:2]})),
        ],
    )
    with get_db() as conn:
        rows2 = {
            row["id"]: row["warp"]
            for row in conn.execute("SELECT id, warp FROM text_blocks").fetchall()
        }
    saved_quad = json.loads(rows2["w5"])
    assert saved_quad["preset"] == "perspective"
    assert saved_quad["quad"] == quad
    saved_flip = json.loads(rows2["w6"])
    assert saved_flip["preset"] == "none"
    assert saved_flip["flipH"] is True
    assert rows2["w7"] is None


def test_save_blocks_recalculates_page_status(make_page, tmp_path):
    page_id = make_page(page_number=1)

    assert save_page_blocks_service(page_id, []) == "raw"
    assert save_page_blocks_service(page_id, [_block("b1")]) == "detected"

    # Наличие файла клина при отсутствии перевода даёт cleaned.
    clean_file = tmp_path / "clean" / "001.png"
    clean_file.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (20, 20), "white").save(clean_file)
    with db_session() as cur:
        cur.execute(
            "UPDATE pages SET clean_path = ?, status = 'detected' WHERE id = ?",
            (str(clean_file), page_id),
        )
    assert save_page_blocks_service(page_id, [_block("b2")]) == "cleaned"

    assert save_page_blocks_service(page_id, [_block("b3", rus_text="Текст")]) == "translated"
    # Если clean_path отсутствует, пустой список не считается cleaned.
    with db_session() as cur:
        cur.execute("UPDATE pages SET clean_path = NULL WHERE id = ?", (page_id,))
    assert save_page_blocks_service(page_id, []) == "detected"

    # Статус done не понижается даже при сохранении пустого списка.
    with db_session() as cur:
        cur.execute("UPDATE pages SET status = 'done' WHERE id = ?", (page_id,))
    assert save_page_blocks_service(page_id, [_block("b4")]) == "done"


def test_resolve_clean_status():
    assert resolve_clean_status("done", has_rus=True) == "done"
    assert resolve_clean_status("translated") == "translated"
    assert resolve_clean_status("received", has_rus=True) == "translated"
    assert resolve_clean_status("raw") == "cleaned"
    assert resolve_clean_status(None) == "cleaned"


def test_clean_empty_page_is_skipped_and_keeps_existing_clean_path(make_page, tmp_path):
    page_id = make_page(page_number=1)
    clean_file = tmp_path / "manga" / "clean" / "001.png"
    clean_file.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (10, 10), "white").save(clean_file)
    with db_session() as cur:
        cur.execute(
            "UPDATE pages SET clean_path = ?, status = 'cleaned' WHERE id = ?",
            (str(clean_file), page_id),
        )

    clean_path, status, stats, reshaped_boxes = clean_page_bubbles_service(page_id)

    assert clean_path == str(clean_file)
    assert status == "cleaned"
    assert stats == {"white": 0, "inpaint": 0, "skipped": 1}
    assert reshaped_boxes == []


def test_clean_page_preserves_grayscale_channel_layout(make_page):
    page_id = make_page(page_number=1)
    with get_db() as conn:
        orig_path = conn.execute(
            "SELECT file_path FROM pages WHERE id = ?", (page_id,)
        ).fetchone()["file_path"]
    # Исходный скан в градации серого.
    Image.new("L", (180, 240), 255).save(orig_path)
    save_page_blocks_service(
        page_id,
        [_block("gray1", x=0.2, y=0.2, width=0.5, height=0.4, class_id=0)],
    )

    clean_path, _status, _stats, _reshaped = clean_page_bubbles_service(page_id, clean_mode="white")

    assert clean_path is not None
    with Image.open(clean_path) as cleaned:
        assert cleaned.mode == "L"


def _png_bytes(color: str = "white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (32, 32), color).save(buf, format="PNG")
    return buf.getvalue()


def _set_export_format(value: str) -> None:
    with db_session() as cur:
        cur.execute("UPDATE global_settings SET export_format = ? WHERE id = 1", (value,))
    invalidate_global_settings_cache()


def test_translated_export_replaces_old_format_and_marks_done(make_page):
    page_id = make_page(page_number=1)
    with db_session() as cur:
        cur.execute("SELECT file_path FROM pages WHERE id = ?", (page_id,))
        orig_path = cur.fetchone()["file_path"]

    translated_dir = os.path.join(os.path.dirname(orig_path), "translated")

    _set_export_format("png")
    res = save_translated_page(
        page_id, UploadFile(file=io.BytesIO(_png_bytes()), filename="page.png")
    )
    png_path = res["saved_path"]
    assert png_path.endswith(".png")
    assert os.path.exists(png_path)

    _set_export_format("webp")
    res = save_translated_page(
        page_id, UploadFile(file=io.BytesIO(_png_bytes("gray")), filename="page.png")
    )
    webp_path = res["saved_path"]
    assert webp_path.endswith(".webp")
    assert os.path.exists(webp_path)
    assert not os.path.exists(png_path)  # старый формат удалён
    assert sorted(os.listdir(translated_dir)) == [os.path.basename(webp_path)]

    assert _page_row(page_id)["status"] == "done"


def _write_png(path, arr, mode="RGB"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, mode=mode).save(str(path), format="PNG")


def test_clean_history_delta_steps_undo_and_trim(tmp_path):
    orig_path = str(tmp_path / "manga" / "001.png")
    clean_path = tmp_path / "manga" / "clean" / "001.png"

    base = np.full((40, 50, 3), 255, dtype=np.uint8)
    _write_png(clean_path, base)
    states = [base.copy()]
    page_id = 101

    # 7 шагов при дефолтном лимите 5: старые два должны вытесниться.
    for step in range(1, 8):
        baseline = capture_clean_baseline(str(clean_path))
        arr = states[-1].copy()
        arr[5:10, 5:12] = [step * 10, 0, 0]
        arr[20 + step : 22 + step, 30:35] = [0, step * 10, 0]
        _write_png(clean_path, arr)
        states.append(arr)
        assert record_clean_step(page_id, orig_path, str(clean_path), baseline)
        assert get_clean_history_depth(page_id) == min(step, 5)

    # На диске не осталось полных бэкапов — только актуальный clean.
    assert not list(clean_path.parent.glob("*_undo_backup*"))

    # Откатываются 5 последних шагов (7 -> 2), затем история пуста.
    for expected_index in range(6, 1, -1):
        res = undo_clean_step(page_id, str(clean_path))
        assert res.status == "restored"
        restored = load_clean_image(str(clean_path))
        assert restored.mode == "RGB"
        assert np.array_equal(restored.array, states[expected_index])
    assert get_clean_history_depth(page_id) == 0
    assert undo_clean_step(page_id, str(clean_path)).status == "empty"


def test_clean_history_respects_configured_limit(tmp_path):
    orig_path = str(tmp_path / "manga" / "001.png")
    clean_path = tmp_path / "manga" / "clean" / "001.png"
    arr = np.full((20, 20, 3), 200, dtype=np.uint8)
    _write_png(clean_path, arr)

    with db_session() as cur:
        cur.execute("UPDATE global_settings SET clean_undo_steps = 2 WHERE id = 1")
    invalidate_global_settings_cache()

    page_id = 102
    for i in range(4):
        baseline = capture_clean_baseline(str(clean_path))
        arr = arr.copy()
        arr[i, i] = 1
        _write_png(clean_path, arr)
        record_clean_step(page_id, orig_path, str(clean_path), baseline)
        assert get_clean_history_depth(page_id) == min(i + 1, 2)

    assert undo_clean_step(page_id, str(clean_path)).status == "restored"
    assert undo_clean_step(page_id, str(clean_path)).status == "restored"
    assert undo_clean_step(page_id, str(clean_path)).status == "empty"


def test_clean_history_conflict_does_not_overwrite_external_change(tmp_path):
    orig_path = str(tmp_path / "manga" / "001.png")
    clean_path = tmp_path / "manga" / "clean" / "001.png"
    arr = np.full((20, 20, 3), 255, dtype=np.uint8)
    _write_png(clean_path, arr)

    page_id = 103
    baseline = capture_clean_baseline(str(clean_path))
    changed = arr.copy()
    changed[2:4, 2:4] = 10
    _write_png(clean_path, changed)
    record_clean_step(page_id, orig_path, str(clean_path), baseline)

    external = changed.copy()
    external[10:12, 10:12] = 99
    _write_png(clean_path, external)

    res = undo_clean_step(page_id, str(clean_path))
    assert res.status == "conflict"
    assert np.array_equal(load_clean_image(str(clean_path)).array, external)
    assert get_clean_history_depth(page_id) == 1


@pytest.mark.parametrize(
    "mode,shape",
    [
        ("L", (16, 20)),
        ("LA", (16, 20, 2)),
        ("RGB", (16, 20, 3)),
        ("RGBA", (16, 20, 4)),
    ],
)
def test_clean_history_patch_preserves_image_mode(tmp_path, mode, shape):
    orig_path = str(tmp_path / "manga" / "001.png")
    clean_path = tmp_path / "manga" / "clean" / "001.png"
    rng = np.random.default_rng(7)
    base = rng.integers(0, 256, size=shape, dtype=np.uint8)
    _write_png(clean_path, base, mode=mode)

    page_id = 104
    baseline = capture_clean_baseline(str(clean_path))
    changed = base.copy()
    changed[3:7, 4:9] = 128
    _write_png(clean_path, changed, mode=mode)
    record_clean_step(page_id, orig_path, str(clean_path), baseline)

    assert undo_clean_step(page_id, str(clean_path)).status == "restored"
    restored = load_clean_image(str(clean_path))
    assert restored.mode == mode
    assert np.array_equal(restored.array, base)


def test_undo_clean_handler_restores_patch_then_raw(make_page, tmp_path):
    page_id = make_page(page_number=1)
    with get_db() as conn:
        row = conn.execute("SELECT file_path FROM pages WHERE id = ?", (page_id,)).fetchone()
    orig_path = str(row["file_path"])
    clean_path = tmp_path / "manga" / "clean" / "001.png"

    first = np.full((30, 30, 3), 255, dtype=np.uint8)
    first[4:8, 4:8] = 50
    _write_png(clean_path, first)
    baseline_raw = capture_clean_baseline(None)
    record_clean_step(page_id, orig_path, str(clean_path), baseline_raw)

    second = first.copy()
    second[10:15, 10:15] = 120
    baseline_patch = capture_clean_baseline(str(clean_path))
    save_clean_image_atomic(str(clean_path), second, "RGB")
    record_clean_step(page_id, orig_path, str(clean_path), baseline_patch)

    with db_session() as cur:
        cur.execute(
            "UPDATE pages SET clean_path = ?, status = 'cleaned' WHERE id = ?",
            (str(clean_path), page_id),
        )

    res_patch = _undo_last_clean_step_locked(page_id)
    assert res_patch["success"] and res_patch["restored_from_backup"]
    assert res_patch["clean_path"] == str(clean_path)
    assert np.array_equal(load_clean_image(str(clean_path)).array, first)
    assert _page_row(page_id)["clean_path"] == str(clean_path)

    res_raw = _undo_last_clean_step_locked(page_id)
    assert res_raw["success"] and res_raw["restored_from_backup"]
    assert res_raw["clean_path"] == ""
    assert res_raw["page_status"] == "raw"
    assert not clean_path.exists()
    assert _page_row(page_id)["clean_path"] is None
    assert get_clean_history_depth(page_id) == 0


def test_clean_history_clear_other_pages_and_legacy_backups(tmp_path):
    orig1 = str(tmp_path / "manga" / "001.png")
    orig2 = str(tmp_path / "manga" / "002.png")
    clean_dir = tmp_path / "manga" / "clean"
    clean_dir.mkdir(parents=True)
    arr = np.full((12, 12, 3), 255, dtype=np.uint8)
    clean1 = clean_dir / "001.png"
    clean2 = clean_dir / "002.png"
    _write_png(clean1, arr)
    _write_png(clean2, arr)

    page1, page2 = 201, 202
    b1 = capture_clean_baseline(str(clean1))
    b2 = capture_clean_baseline(str(clean2))
    changed = arr.copy()
    changed[1, 1] = 0
    _write_png(clean1, changed)
    _write_png(clean2, changed)
    record_clean_step(page1, orig1, str(clean1), b1)
    record_clean_step(page2, orig2, str(clean2), b2)
    assert get_clean_history_depth(page1) == 1
    assert get_clean_history_depth(page2) == 1

    clear_other_clean_histories(page1)
    assert get_clean_history_depth(page1) == 1
    assert get_clean_history_depth(page2) == 0

    # Старые дисковые бэкапы других страниц при открытии страницы чистятся.
    (clean_dir / "001_undo_backup.png").write_bytes(b"legacy")
    (clean_dir / "002_undo_backup_001.png").write_bytes(b"other")
    (clean_dir / "003_undo_backup_001.png").write_bytes(b"other")
    cleanup_other_pages_clean_backups(orig1)
    remaining = sorted(p.name for p in clean_dir.glob("*_undo_backup*"))
    assert remaining == ["001_undo_backup.png"]
    clear_all_clean_histories()
