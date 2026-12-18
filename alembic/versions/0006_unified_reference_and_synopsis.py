"""unified reference directory and synopsis

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16 20:00:00.000000

* «Глоссарий» становится единым справочником тайтла: в ``glossary``
  добавляются тип записи (``entry_type``: term/character) и поля персонажа
  (``original_name``, ``description``, ``role``).
* Персонажи из таблицы ``characters`` переносятся в справочник без потерь:
  совпадения по имени/оригиналу объединяются, различия сохраняются в полях.
  Сама таблица ``characters`` остаётся для совместимости старых API/отката.
* Синопсис синхронизируется между ``series.description`` и
  ``translator_titles.description`` (общее поле тайтла).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def _norm(value: str | None) -> str:
    return " ".join(str(value or "").strip().casefold().split())


def upgrade() -> None:
    bind = op.get_bind()
    columns = {row[1] for row in bind.exec_driver_sql("PRAGMA table_info(glossary)").fetchall()}
    if "entry_type" not in columns:
        op.add_column(
            "glossary",
            sa.Column("entry_type", sa.Text(), nullable=False, server_default=sa.text("'term'")),
        )
    if "original_name" not in columns:
        op.add_column(
            "glossary",
            sa.Column("original_name", sa.Text(), nullable=False, server_default=sa.text("''")),
        )
    if "description" not in columns:
        op.add_column(
            "glossary",
            sa.Column("description", sa.Text(), nullable=False, server_default=sa.text("''")),
        )
    if "role" not in columns:
        op.add_column(
            "glossary",
            sa.Column("role", sa.Text(), nullable=False, server_default=sa.text("''")),
        )

    # Переносим персонажей в единый справочник (идемпотентно).
    characters_exists = bind.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='characters'"
    ).fetchone()
    if characters_exists:
        rows = bind.exec_driver_sql(
            "SELECT id, title_id, name, original_name, description, role FROM characters ORDER BY id"
        ).fetchall()
        for _cid, title_id, name, original_name, description, role in rows:
            rus = (name or "").strip()
            orig = (original_name or "").strip()
            desc = (description or "").strip()
            role_text = (role or "").strip()
            if not rus:
                continue
            existing = bind.exec_driver_sql(
                "SELECT id, entry_type, jap_word, rus_word, context, original_name, description, role "
                "FROM glossary WHERE title_id = ? ORDER BY id",
                (title_id,),
            ).fetchall()
            match = None
            for row in existing:
                gid, etype, jap, g_rus, g_ctx, g_orig, g_desc, g_role = row
                if _norm(g_rus) != _norm(rus):
                    continue
                g_jap = _norm(jap)
                g_orig_norm = _norm(g_orig)
                if orig:
                    if g_jap and g_jap not in (_norm(orig), _norm(rus)):
                        continue
                    if g_orig_norm and g_orig_norm not in (_norm(orig), _norm(rus)):
                        continue
                match = row
                break
            if match is not None:
                gid, etype, jap, g_rus, g_ctx, g_orig, g_desc, g_role = match
                new_orig = g_orig or orig or (jap if etype == "character" else "")
                new_desc = g_desc or desc
                new_role = g_role or role_text
                new_ctx = g_ctx or desc or role_text
                new_type = "character" if (etype == "character" or orig or role_text) else etype
                bind.exec_driver_sql(
                    "UPDATE glossary SET entry_type = ?, original_name = ?, description = ?, role = ?, "
                    "context = ?, jap_word = CASE WHEN COALESCE(jap_word,'') = '' THEN ? ELSE jap_word END "
                    "WHERE id = ?",
                    (new_type, new_orig, new_desc, new_role, new_ctx, orig, gid),
                )
            else:
                bind.exec_driver_sql(
                    "INSERT INTO glossary (title_id, jap_word, rus_word, context, entry_type, "
                    "original_name, description, role) VALUES (?, ?, ?, ?, 'character', ?, ?, ?)",
                    (title_id, orig, rus, desc or role_text, orig, desc, role_text),
                )

    # Синопсис: единое поле series.description; переносим старые значения из переводчика.
    bind.exec_driver_sql(
        """
        UPDATE series
        SET description = (
            SELECT t.description FROM translator_titles t
            WHERE t.canonical_series_id = series.id
            ORDER BY t.id LIMIT 1
        )
        WHERE COALESCE(TRIM(series.description), '') = ''
          AND EXISTS (
              SELECT 1 FROM translator_titles t
              WHERE t.canonical_series_id = series.id
                AND COALESCE(TRIM(t.description), '') != ''
          )
        """
    )
    bind.exec_driver_sql(
        """
        UPDATE translator_titles
        SET description = COALESCE(
            (SELECT s.description FROM series s WHERE s.id = translator_titles.canonical_series_id),
            description,
            ''
        )
        WHERE canonical_series_id IS NOT NULL
        """
    )


def downgrade() -> None:
    # Данные персонажей остаются в исходной таблице characters.
    with op.batch_alter_table("glossary") as batch:
        batch.drop_column("role")
        batch.drop_column("description")
        batch.drop_column("original_name")
        batch.drop_column("entry_type")
