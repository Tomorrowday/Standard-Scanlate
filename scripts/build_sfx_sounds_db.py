"""Сборка SQLite-базы словаря звуков SFX из таблицы J-E-R_Sounds (.xlsx).

Использование:
    python scripts/build_sfx_sounds_db.py docs/J-E-R_Sounds_v025.xlsx
    python scripts/build_sfx_sounds_db.py <xlsx> --output src/scanlate/translator/data/sfx_sounds.sqlite

Скрипт читает первый лист xlsx стандартной библиотекой (без openpyxl) и
пересобирает файл БД целиком. Приложение в рантайме читает только SQLite-файл.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Dict, List, Sequence

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scanlate.translator.services.sfx_dictionary import (  # noqa: E402
    normalize_kana,
    normalize_plain,
    split_translations,
)

DEFAULT_OUTPUT = ROOT / "src" / "scanlate" / "translator" / "data" / "sfx_sounds.sqlite"

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

_HEADER_ALIASES = {
    "snd_katakana": "reading_katakana",
    "snd_hiragana": "reading_hiragana",
    "snd_en": "reading_romaji",
    "trans_ru": "trans_ru",
    "rough": "rough",
    "exact": "exact",
    "n": "reading_ru",
}


def _clean_text(value: str) -> str:
    text = (value or "").replace("\xa0", " ")
    return re.sub(r"\s+", " ", text).strip()


def _clean_meaning(value: str) -> str:
    text = _clean_text(value)
    if text in {"", "-", "–", "—"}:
        return ""
    return text


def _resolve_first_sheet_path(zf: zipfile.ZipFile) -> str:
    try:
        wb = ET.fromstring(zf.read("xl/workbook.xml"))
        sheets = wb.find(f"{_NS}sheets")
        first = sheets[0] if sheets is not None and len(sheets) else None
        rel_id = first.attrib.get(f"{_REL_NS}id") if first is not None else None
        rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
        for rel in rels:
            if rel.attrib.get("Id") == rel_id:
                target = (rel.attrib.get("Target") or "").lstrip("/")
                if target.startswith("xl/"):
                    return target
                return f"xl/{target}"
    except (KeyError, IndexError, ET.ParseError):
        pass
    return "xl/worksheets/sheet1.xml"


def read_first_sheet_rows(xlsx_path: Path) -> List[Dict[str, str]]:
    with zipfile.ZipFile(xlsx_path) as zf:
        shared_strings: List[str] = []
        try:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.findall(f"{_NS}si"):
                shared_strings.append(
                    "".join(t.text or "" for t in si.iter(f"{_NS}t"))
                )
        except KeyError:
            pass

        sheet_path = _resolve_first_sheet_path(zf)
        sheet_root = ET.fromstring(zf.read(sheet_path))
        sheet_data = sheet_root.find(f"{_NS}sheetData")
        if sheet_data is None:
            return []

        rows: List[Dict[str, str]] = []
        for row_el in sheet_data.findall(f"{_NS}row"):
            values: Dict[str, str] = {}
            for cell in row_el.findall(f"{_NS}c"):
                ref = cell.attrib.get("r") or ""
                match = re.match(r"([A-Z]+)", ref)
                if not match:
                    continue
                col = match.group(1)
                cell_type = cell.attrib.get("t")
                value_el = cell.find(f"{_NS}v")
                inline_el = cell.find(f"{_NS}is")
                if cell_type == "s" and value_el is not None and value_el.text:
                    try:
                        value = shared_strings[int(value_el.text)]
                    except (ValueError, IndexError):
                        value = ""
                elif cell_type == "inlineStr" and inline_el is not None:
                    value = "".join(t.text or "" for t in inline_el.iter(f"{_NS}t"))
                else:
                    value = value_el.text if value_el is not None and value_el.text else ""
                values[col] = _clean_text(value)
            rows.append(values)
        return rows


def parse_entries(rows: Sequence[Dict[str, str]]) -> List[dict]:
    if not rows:
        return []

    header_row = rows[0]
    col_to_field: Dict[str, str] = {}
    for col, raw_name in header_row.items():
        name = _clean_text(raw_name).casefold()
        field = _HEADER_ALIASES.get(name)
        if field:
            col_to_field[col] = field

    if "reading_katakana" not in col_to_field.values():
        col_to_field = {
            "A": "reading_ru",
            "B": "reading_romaji",
            "C": "reading_katakana",
            "D": "reading_hiragana",
            "E": "trans_ru",
            "G": "rough",
            "H": "exact",
        }

    entries: List[dict] = []
    for row_idx, row in enumerate(rows[1:], start=2):
        data = {field: row.get(col, "") for col, field in col_to_field.items()}
        katakana = _clean_text(data.get("reading_katakana", ""))
        hiragana = _clean_text(data.get("reading_hiragana", ""))
        romaji = _clean_text(data.get("reading_romaji", ""))
        ru_reading = _clean_text(data.get("reading_ru", ""))
        suggestions = split_translations(data.get("trans_ru", ""))
        rough = _clean_meaning(data.get("rough", ""))
        exact = _clean_meaning(data.get("exact", ""))

        if not (katakana or hiragana or romaji or ru_reading):
            continue
        if not suggestions and not rough and not exact:
            continue

        entries.append(
            {
                "row_num": row_idx,
                "reading_katakana": katakana,
                "reading_hiragana": hiragana,
                "reading_romaji": romaji,
                "reading_ru": ru_reading,
                "suggestions": suggestions,
                "rough": rough,
                "exact": exact,
            }
        )
    return entries


def write_sqlite(entries: Sequence[dict], output_path: Path, source_name: str) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_name(output_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    conn = sqlite3.connect(str(tmp_path))
    try:
        conn.executescript(
            """
            PRAGMA journal_mode = OFF;
            PRAGMA synchronous = OFF;

            CREATE TABLE meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE sfx_entries (
                id INTEGER PRIMARY KEY,
                row_num INTEGER NOT NULL,
                reading_katakana TEXT NOT NULL DEFAULT '',
                reading_hiragana TEXT NOT NULL DEFAULT '',
                reading_romaji TEXT NOT NULL DEFAULT '',
                reading_ru TEXT NOT NULL DEFAULT '',
                rough TEXT NOT NULL DEFAULT '',
                exact TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE sfx_suggestions (
                entry_id INTEGER NOT NULL REFERENCES sfx_entries(id) ON DELETE CASCADE,
                position INTEGER NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY (entry_id, position)
            );

            CREATE TABLE sfx_keys (
                kind TEXT NOT NULL CHECK (kind IN ('kana', 'plain')),
                key TEXT NOT NULL,
                entry_id INTEGER NOT NULL REFERENCES sfx_entries(id) ON DELETE CASCADE,
                PRIMARY KEY (kind, key, entry_id)
            );

            CREATE INDEX idx_sfx_keys_lookup ON sfx_keys(kind, key);
            CREATE INDEX idx_sfx_suggestions_entry ON sfx_suggestions(entry_id, position);
            """
        )

        for entry_id, entry in enumerate(entries, start=1):
            conn.execute(
                """
                INSERT INTO sfx_entries
                    (id, row_num, reading_katakana, reading_hiragana, reading_romaji, reading_ru, rough, exact)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    entry_id,
                    entry["row_num"],
                    entry["reading_katakana"],
                    entry["reading_hiragana"],
                    entry["reading_romaji"],
                    entry["reading_ru"],
                    entry["rough"],
                    entry["exact"],
                ),
            )
            for pos, value in enumerate(entry["suggestions"], start=1):
                conn.execute(
                    "INSERT INTO sfx_suggestions (entry_id, position, value) VALUES (?, ?, ?)",
                    (entry_id, pos, value),
                )

            kana_keys: List[str] = []
            for raw in (entry["reading_katakana"], entry["reading_hiragana"]):
                key = normalize_kana(raw)
                if key and key not in kana_keys:
                    kana_keys.append(key)
            for key in kana_keys:
                conn.execute(
                    "INSERT OR IGNORE INTO sfx_keys (kind, key, entry_id) VALUES ('kana', ?, ?)",
                    (key, entry_id),
                )

            plain_keys: List[str] = []
            for raw in (entry["reading_romaji"], entry["reading_ru"]):
                key = normalize_plain(raw)
                if key and key not in plain_keys:
                    plain_keys.append(key)
            for key in plain_keys:
                conn.execute(
                    "INSERT OR IGNORE INTO sfx_keys (kind, key, entry_id) VALUES ('plain', ?, ?)",
                    (key, entry_id),
                )

        conn.executemany(
            "INSERT INTO meta (key, value) VALUES (?, ?)",
            [
                ("schema_version", "1"),
                ("source", source_name),
                ("entries_count", str(len(entries))),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    tmp_path.replace(output_path)


def main() -> int:
    parser = argparse.ArgumentParser(description="Собрать SQLite-базу SFX из xlsx-таблицы")
    parser.add_argument("xlsx", type=Path, help="Путь к таблице J-E-R_Sounds (.xlsx)")
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"Куда сохранить SQLite-базу (по умолчанию {DEFAULT_OUTPUT})",
    )
    args = parser.parse_args()

    xlsx_path = args.xlsx
    if not xlsx_path.is_file():
        print(f"Файл не найден: {xlsx_path}", file=sys.stderr)
        return 1

    rows = read_first_sheet_rows(xlsx_path)
    entries = parse_entries(rows)
    write_sqlite(entries, args.output, xlsx_path.name)
    print(f"Готово: {len(entries)} записей -> {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
