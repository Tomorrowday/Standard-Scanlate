"""Создание канонических сущностей библиотеки при импорте проектов переводчика.

После объединения БД (этап 3) у каждого тайтла/главы переводчика есть
каноническая пара в таблицах трекера `series` / `chapters`, связанная через
`series_links` / `chapter_links`. Legacy-ID переводчика при этом сохраняются
в `translator_titles.id` и `translator_chapters.id`.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timezone
from typing import Optional, Tuple

from scanlate.translator.services.library_paths import new_uid, number_meta

_PLAIN_NUMBER_LABEL_RE = re.compile(r"^[\s\d.,:_/#-]+$")


def _db_now() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None).strftime("%Y-%m-%d %H:%M:%S.%f")


def _db_today() -> str:
    """Дата без времени для Date-колонок (released_at/downloaded_at и т.п.)."""
    return date.today().isoformat()


def preferred_chapter_label(canonical_label, fallback) -> str:
    """Имя главы для переводчика: канонический label приоритетнее legacy-строки.

    Если канонический label — просто номер ("2"), а fallback содержит читаемое
    имя ("Глава 2", "Chapter 1"), сохраняем fallback.
    """
    label = str(canonical_label or "").strip()
    fb = str(fallback or "").strip()
    if label and not _PLAIN_NUMBER_LABEL_RE.fullmatch(label):
        return label
    return fb or label


def sync_title_chapter_labels(cur, title_id: Optional[int] = None) -> int:
    """Подтягивает в translator_chapters.chapter_number канонические labels."""
    where = "WHERE tc.title_id = ?" if title_id is not None else ""
    params = (title_id,) if title_id is not None else ()
    rows = cur.execute(
        f"""
        SELECT tc.id, tc.chapter_number, ch.label AS canonical_label
        FROM translator_chapters tc
        JOIN chapters ch ON ch.id = tc.canonical_chapter_id
        {where}
        """,
        params,
    ).fetchall()
    changed = 0
    for row in rows:
        new_value = preferred_chapter_label(row["canonical_label"], row["chapter_number"])
        if new_value and new_value != row["chapter_number"]:
            cur.execute(
                "UPDATE translator_chapters SET chapter_number = ? WHERE id = ?",
                (new_value, row["id"]),
            )
            changed += 1
    return changed


def sync_all_translator_chapter_labels(cur) -> int:
    return sync_title_chapter_labels(cur, None)


def create_translator_title(
    cur,
    name: str,
    folder_path: str,
    uid: Optional[str] = None,
) -> Tuple[int, int, str]:
    """Создаёт каноническую серию, тайтл переводчика и связь series_links.

    Возвращает (translator_title_id, canonical_series_id, uid).
    """
    title_uid = uid or new_uid()
    now = _db_now()
    platform = "local"
    cur.execute(
        """
        INSERT INTO series (
            uid, title_original, title_ru, platform, source_url, description,
            status, is_tracked, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, '', 'ongoing', 0, ?, ?)
        """,
        (
            title_uid,
            name,
            name,
            platform,
            f"library://{title_uid}",
            now,
            now,
        ),
    )
    series_id = int(cur.lastrowid)

    cur.execute(
        "INSERT INTO translator_titles (canonical_series_id, name, folder_path) VALUES (?, ?, ?)",
        (series_id, name, folder_path),
    )
    title_id = int(cur.lastrowid)

    cur.execute(
        "INSERT INTO series_links (series_uid, tracker_series_id, translator_title_id) VALUES (?, ?, ?)",
        (title_uid, series_id, title_id),
    )
    return title_id, series_id, title_uid


def create_translator_chapter(
    cur,
    title_id: int,
    chapter_number: str,
    folder_path: Optional[str],
    uid: Optional[str] = None,
) -> Tuple[int, int, str]:
    """Создаёт (или переиспользует) каноническую главу, главу переводчика и связь chapter_links.

    Каноническая глава могла остаться в ``chapters`` после удаления главы из
    переводчика или быть создана трекером по sidecar/номеру. В этом случае
    новая строка ``chapters`` не создаётся: существующая глава привязывается
    к ``translator_chapters`` и ``chapter_links``.

    Возвращает (translator_chapter_id, canonical_chapter_id, uid).
    """
    title_row = cur.execute(
        """
        SELECT t.canonical_series_id, s.uid AS series_uid
        FROM translator_titles t
        JOIN series s ON s.id = t.canonical_series_id
        WHERE t.id = ?
        """,
        (title_id,),
    ).fetchone()
    if title_row is None:
        raise ValueError(f"Тайтл переводчика не найден: {title_id}")
    series_id = int(title_row["canonical_series_id"])
    series_uid = title_row["series_uid"]

    chapter_uid = uid or new_uid()
    meta = number_meta(chapter_number)
    number = meta["number"]
    kind = meta["kind"]
    label = meta["label"] or str(chapter_number)
    now = _db_now()
    today = _db_today()

    existing_chapter = cur.execute(
        "SELECT id, series_id, uid, label FROM chapters WHERE uid = ?",
        (chapter_uid,),
    ).fetchone()
    if existing_chapter is not None and int(existing_chapter["series_id"]) != series_id:
        raise ValueError(
            f"UID главы {chapter_uid} уже принадлежит другой серии (глава #{existing_chapter['id']})"
        )
    if existing_chapter is None and number is not None:
        existing_chapter = cur.execute(
            """
            SELECT id, series_id, uid, label FROM chapters
            WHERE series_id = ? AND kind = ? AND number = ?
            LIMIT 1
            """,
            (series_id, kind, number),
        ).fetchone()

    if existing_chapter is not None:
        canonical_chapter_id = int(existing_chapter["id"])
        display_number = preferred_chapter_label(
            existing_chapter["label"], chapter_number
        )
        existing_uid = existing_chapter["uid"]
        if existing_uid:
            chapter_uid = str(existing_uid)
        else:
            cur.execute(
                "UPDATE chapters SET uid = ? WHERE id = ?",
                (chapter_uid, canonical_chapter_id),
            )
        translator_row = cur.execute(
            """
            SELECT id, title_id, folder_path, chapter_number
            FROM translator_chapters
            WHERE canonical_chapter_id = ?
            """,
            (canonical_chapter_id,),
        ).fetchone()
        if translator_row is not None:
            if int(translator_row["title_id"]) != int(title_id):
                raise ValueError(
                    f"Глава #{canonical_chapter_id} уже привязана к другому тайтлу "
                    f"({translator_row['title_id']})"
                )
            translator_chapter_id = int(translator_row["id"])
            new_folder = str(folder_path) if folder_path else translator_row["folder_path"]
            if (
                new_folder != translator_row["folder_path"]
                or display_number != translator_row["chapter_number"]
            ):
                cur.execute(
                    """
                    UPDATE translator_chapters
                    SET chapter_number = ?, folder_path = ?
                    WHERE id = ?
                    """,
                    (display_number, new_folder, translator_chapter_id),
                )
        else:
            cur.execute(
                """
                INSERT INTO translator_chapters (
                    canonical_chapter_id, title_id, chapter_number, folder_path
                ) VALUES (?, ?, ?, ?)
                """,
                (canonical_chapter_id, title_id, display_number, folder_path),
            )
            translator_chapter_id = int(cur.lastrowid)
        cur.execute(
            "DELETE FROM chapter_links WHERE chapter_uid = ? OR tracker_chapter_id = ? OR translator_chapter_id = ?",
            (chapter_uid, canonical_chapter_id, translator_chapter_id),
        )
        cur.execute(
            """
            INSERT INTO chapter_links (
                chapter_uid, series_uid, tracker_chapter_id, translator_chapter_id
            ) VALUES (?, ?, ?, ?)
            """,
            (chapter_uid, series_uid, canonical_chapter_id, translator_chapter_id),
        )
        return translator_chapter_id, canonical_chapter_id, chapter_uid

    cur.execute(
        """
        INSERT INTO chapters (
            series_id, uid, number, label, kind, released, released_at, first_seen_at,
            downloaded, downloaded_at, translated, published, access_status, raw_status,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, 1, ?, ?, 1, ?, 0, 0, 'unknown', 'none', ?, ?)
        """,
        (series_id, chapter_uid, number, label, kind, today, now, today, now, now),
    )
    canonical_chapter_id = int(cur.lastrowid)

    cur.execute(
        """
        INSERT INTO translator_chapters (
            canonical_chapter_id, title_id, chapter_number, folder_path
        ) VALUES (?, ?, ?, ?)
        """,
        (canonical_chapter_id, title_id, str(chapter_number), folder_path),
    )
    translator_chapter_id = int(cur.lastrowid)

    cur.execute(
        """
        INSERT INTO chapter_links (
            chapter_uid, series_uid, tracker_chapter_id, translator_chapter_id
        ) VALUES (?, ?, ?, ?)
        """,
        (chapter_uid, series_uid, canonical_chapter_id, translator_chapter_id),
    )
    return translator_chapter_id, canonical_chapter_id, chapter_uid


def get_title_uid(cur, title_id: int) -> Optional[str]:
    row = cur.execute(
        """
        SELECT s.uid AS uid
        FROM translator_titles t
        JOIN series s ON s.id = t.canonical_series_id
        WHERE t.id = ?
        """,
        (title_id,),
    ).fetchone()
    return row["uid"] if row else None
