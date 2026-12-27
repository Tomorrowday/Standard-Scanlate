# services/chapter_service_ops/hyphenation.py
# Массовое применение режима переносов ко всем блокам главы

from scanlate.translator.database import db_session
from scanlate.translator.logger import logger


def apply_hyphenation_to_chapter_service(chapter_id: int, min_hyphens: bool) -> int:
    """Принудительно выставляет min_hyphens всем баблам всех страниц главы."""
    value = 1 if min_hyphens else 0
    with db_session() as cur:
        cur.execute(
            """
            UPDATE text_blocks
            SET min_hyphens = ?
            WHERE page_id IN (SELECT id FROM pages WHERE chapter_id = ?)
            """,
            (value, chapter_id),
        )
        affected = cur.rowcount
    logger.info(
        f"Для главы {chapter_id} обновлён режим переносов (min_hyphens={value}) для {affected} блоков."
    )
    return affected
