from fastapi import HTTPException
from scanlate.translator.database import get_db
from scanlate.translator.logger import logger
from scanlate.translator.schemas import SavePageBlocksRequest
from scanlate.translator.services.page_service import save_page_blocks_service
from scanlate.translator.services.page_service_ops import backfill_page_original_font_sizes

_BLOCKS_SQL = """
    SELECT id, page_id, class_id, x, y, width, height, rotation, jap_text, rus_text, speaker, order_index,
           font_size, original_font_size, original_ink_box, font_family, is_bold, is_italic, is_uppercase, has_stroke, text_color, stroke_color,
           shape, padding_mode, padding_x, padding_y, min_hyphens, hanging_punctuation, text_align, warp, status
    FROM text_blocks
    WHERE page_id = ?
    ORDER BY order_index ASC
"""


def _load_blocks(page_id: int) -> list[dict]:
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(_BLOCKS_SQL, (page_id,))
        return [dict(r) for r in cursor.fetchall()]


def get_page_blocks(page_id: int):
    blocks = _load_blocks(page_id)
    # Старые страницы/ручные блоки без замера: досчитываем кегль оригинала
    # по скану при первой загрузке (дальше значение уже хранится в БД).
    if any(b.get("original_font_size") is None for b in blocks):
        try:
            changed = backfill_page_original_font_sizes(page_id)
            if changed:
                blocks = _load_blocks(page_id)
        except Exception as exc:
            logger.warning(f"Не удалось досчитать кегль оригинала для страницы {page_id}: {exc}")

    return {"success": True, "blocks": blocks}


def save_page_blocks_endpoint(page_id: int, req: SavePageBlocksRequest):
    try:
        page_status = save_page_blocks_service(page_id, req.blocks)
        return {"success": True, "saved_count": len(req.blocks), "page_status": page_status}
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
