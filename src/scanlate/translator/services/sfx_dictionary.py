# services/sfx_dictionary.py
"""
Словарь звуковых эффектов (SFX) из скомпилированной SQLite-базы J-E-R_Sounds.

Исходная таблица xlsx в рантайме не используется: она один раз конвертируется
скриптом ``scripts/build_sfx_sounds_db.py`` в
``src/scanlate/translator/data/sfx_sounds.sqlite``. Для каждого звука в базе
хранятся готовые русские варианты (trans_ru) и смысл из последних двух
столбцов таблицы (rough / exact).
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Sequence, Tuple

from scanlate.translator.logger import logger

_SFX_DB_PATH = (
    Path(__file__).resolve().parents[1] / "data" / "sfx_sounds.sqlite"
)


@dataclass(frozen=True)
class SfxEntry:
    row: int
    reading_katakana: str
    reading_hiragana: str
    reading_romaji: str
    reading_ru: str
    suggestions: Tuple[str, ...]
    rough: str
    exact: str

    def to_dict(self) -> dict:
        return {
            "row": self.row,
            "reading_katakana": self.reading_katakana,
            "reading_hiragana": self.reading_hiragana,
            "reading_romaji": self.reading_romaji,
            "reading_ru": self.reading_ru,
            "suggestions": list(self.suggestions),
            "rough": self.rough,
            "exact": self.exact,
        }


def sfx_db_path() -> Path:
    return _SFX_DB_PATH


def _clean_text(value: str) -> str:
    text = (value or "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def split_translations(value: str) -> Tuple[str, ...]:
    """Разбивает trans_ru на варианты по запятым верхнего уровня.

    Запятые внутри скобок (например, ``(Собирать бумагу с пола)``) не считаются
    разделителями. Дубликаты и пустые варианты убираются.
    """
    text = _clean_text(value)
    if not text:
        return ()

    parts: List[str] = []
    buf: List[str] = []
    depth = 0
    for ch in text:
        if ch in "([（":
            depth += 1
        elif ch in ")]）" and depth > 0:
            depth -= 1
        if ch == "," and depth == 0:
            part = _clean_text("".join(buf)).rstrip(";")
            if part:
                parts.append(part)
            buf = []
            continue
        buf.append(ch)
    tail = _clean_text("".join(buf)).rstrip(";")
    if tail:
        parts.append(tail)

    seen = set()
    unique: List[str] = []
    for part in parts:
        key = part.casefold()
        if key not in seen:
            seen.add(key)
            unique.append(part)
    return tuple(unique)


def _katakana_to_hiragana(text: str) -> str:
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        # ァ..ヶ (30A1..30F6) -> ぁ..ゖ (3041..3096)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        else:
            out.append(ch)
    return "".join(out)


def normalize_kana(text: str) -> str:
    """Нормализует кану для поиска: NFKC, катакана -> хирагана, без пробелов/знаков."""
    raw = unicodedata.normalize("NFKC", text or "")
    raw = _katakana_to_hiragana(raw)
    out: List[str] = []
    for ch in raw:
        code = ord(ch)
        # Хирагана, знаки озвончения и долгий гласный ー.
        if 0x3041 <= code <= 0x309F or ch == "ー":
            out.append(ch)
    return "".join(out)


def normalize_plain(text: str) -> str:
    """Нормализует латиницу/кириллицу/цифры для точного поиска по ромадзи/записи."""
    raw = unicodedata.normalize("NFKC", text or "").casefold()
    return "".join(ch for ch in raw if ch.isalnum())


_TRAILING_SFX_NOISE_RE = re.compile(r"[っー]+$")
_REPEATED_KANA_RE = re.compile(r"(.)\1+")


def sfx_query_variants(text: str) -> List[str]:
    """Варианты запроса для «умного» поиска SFX.

    В таблице звук часто записан кратко (``ン``), а в манге/OCR он может идти
    с усилительными хвостами: ``ンッ``, ``ンーッ``, ``ゴゴゴ`` и т.п. Сначала
    пробуем точную форму, затем — без хвостовых っ/ー, без всех っ и со
    схлопнутыми повторами одинаковых знаков.
    """
    base = normalize_kana(text)
    if not base:
        return []

    variants: List[str] = []

    def add(value: str) -> None:
        if value and value not in variants:
            variants.append(value)

    add(base)
    add(_TRAILING_SFX_NOISE_RE.sub("", base))
    add(base.replace("っ", ""))
    for value in list(variants):
        collapsed = _REPEATED_KANA_RE.sub(r"\1", value)
        add(collapsed)
        add(_TRAILING_SFX_NOISE_RE.sub("", collapsed))
    return variants


def _open_db() -> sqlite3.Connection | None:
    path = _SFX_DB_PATH
    if not path.is_file():
        logger.warning("База словаря SFX не найдена: %s", path)
        return None
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        logger.warning("Не удалось открыть базу SFX %s: %s", path, exc)
        return None


def _fetch_entries(conn: sqlite3.Connection, entry_ids: Sequence[int]) -> List[SfxEntry]:
    if not entry_ids:
        return []

    placeholders = ",".join("?" for _ in entry_ids)
    rows = conn.execute(
        f"""
        SELECT id, row_num, reading_katakana, reading_hiragana,
               reading_romaji, reading_ru, rough, exact
        FROM sfx_entries
        WHERE id IN ({placeholders})
        """,
        tuple(entry_ids),
    ).fetchall()
    by_id = {int(r["id"]): r for r in rows}

    suggestions_by_id: Dict[int, List[str]] = {}
    sug_rows = conn.execute(
        f"""
        SELECT entry_id, value
        FROM sfx_suggestions
        WHERE entry_id IN ({placeholders})
        ORDER BY entry_id ASC, position ASC
        """,
        tuple(entry_ids),
    ).fetchall()
    for sug in sug_rows:
        suggestions_by_id.setdefault(int(sug["entry_id"]), []).append(sug["value"])

    entries: List[SfxEntry] = []
    for entry_id in entry_ids:
        row = by_id.get(int(entry_id))
        if row is None:
            continue
        entries.append(
            SfxEntry(
                row=int(row["row_num"]),
                reading_katakana=row["reading_katakana"] or "",
                reading_hiragana=row["reading_hiragana"] or "",
                reading_romaji=row["reading_romaji"] or "",
                reading_ru=row["reading_ru"] or "",
                suggestions=tuple(suggestions_by_id.get(int(entry_id), ())),
                rough=row["rough"] or "",
                exact=row["exact"] or "",
            )
        )
    return entries


def _dedupe_ids(ids: Sequence[int]) -> List[int]:
    seen = set()
    result: List[int] = []
    for entry_id in ids:
        if entry_id not in seen:
            seen.add(entry_id)
            result.append(entry_id)
    return result


def lookup_sfx_entries(query: str, limit: int = 8) -> List[SfxEntry]:
    """Ищет записи словаря SFX по японскому написанию (катакана/хирагана),
    а также по ромадзи/кириллической записи. При отсутствии точного совпадения
    ищет вхождение каны в запрос и наоборот."""
    text = (query or "").strip()
    if not text:
        return []

    conn = _open_db()
    if conn is None:
        return []

    try:
        kana_variants = sfx_query_variants(text)
        plain_query = normalize_plain(text)

        matched_ids: List[int] = []
        # Сначала точное совпадение по вариантам запроса (например, «ンッ» -> «ん»).
        for kana_query in kana_variants:
            matched_ids = [
                int(r["entry_id"])
                for r in conn.execute(
                    "SELECT entry_id FROM sfx_keys WHERE kind = 'kana' AND key = ? ORDER BY entry_id",
                    (kana_query,),
                ).fetchall()
            ]
            if matched_ids:
                break
        if not matched_ids and plain_query:
            matched_ids = [
                int(r["entry_id"])
                for r in conn.execute(
                    "SELECT entry_id FROM sfx_keys WHERE kind = 'plain' AND key = ? ORDER BY entry_id",
                    (plain_query,),
                ).fetchall()
            ]

        if not matched_ids and kana_variants:
            # Частичное совпадение полезно, когда OCR добавил лишние знаки/слоги
            # или в таблице записан более короткий/длинный вариант звука.
            key_rows = conn.execute(
                "SELECT DISTINCT key FROM sfx_keys WHERE kind = 'kana' AND length(key) >= 2"
            ).fetchall()
            candidates: List[Tuple[int, str]] = []
            for key_row in key_rows:
                key = key_row["key"]
                distances = [
                    abs(len(variant) - len(key))
                    for variant in kana_variants
                    if key in variant or variant in key
                ]
                if distances:
                    candidates.append((min(distances), key))
            candidates.sort(key=lambda item: (item[0], item[1]))
            for _, key in candidates:
                ids = [
                    int(r["entry_id"])
                    for r in conn.execute(
                        "SELECT entry_id FROM sfx_keys WHERE kind = 'kana' AND key = ? ORDER BY entry_id",
                        (key,),
                    ).fetchall()
                ]
                matched_ids.extend(ids)
                if len(_dedupe_ids(matched_ids)) >= limit:
                    break

        ordered_ids = _dedupe_ids(matched_ids)[:limit]
        return _fetch_entries(conn, ordered_ids)
    except sqlite3.Error as exc:
        logger.warning("Ошибка запроса к базе SFX: %s", exc)
        return []
    finally:
        conn.close()


def lookup_sfx_hints(query: str, limit: int = 8) -> List[dict]:
    return [entry.to_dict() for entry in lookup_sfx_entries(query, limit=limit)]


def sfx_hints_for_export(query: str, limit: int = 8) -> List[dict]:
    """Компактные подсказки для JSON-экспорта главы (только непустые поля)."""
    hints: List[dict] = []
    for entry in lookup_sfx_entries(query, limit=limit):
        item: dict = {}
        if entry.suggestions:
            item["variants"] = list(entry.suggestions)
        if entry.rough:
            item["rough"] = entry.rough
        if entry.exact:
            item["exact"] = entry.exact
        if item:
            hints.append(item)
    return hints


__all__ = [
    "SfxEntry",
    "lookup_sfx_entries",
    "lookup_sfx_hints",
    "normalize_kana",
    "normalize_plain",
    "sfx_db_path",
    "sfx_hints_for_export",
    "sfx_query_variants",
    "split_translations",
]
