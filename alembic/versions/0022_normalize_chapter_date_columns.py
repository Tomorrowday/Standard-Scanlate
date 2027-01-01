"""normalize datetime values stored in date columns

Revision ID: 0022
Revises: 0021
Create Date: 2027-01-01 15:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {row[1] for row in bind.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}


def _has_table(table: str) -> bool:
    bind = op.get_bind()
    row = bind.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _normalize_date_column(table: str, column: str) -> None:
    # Раньше create_translator_chapter() писал сюда дату со временем
    # ("YYYY-MM-DD HH:MM:SS.ffffff"), и SQLAlchemy не мог прочитать Date-колонку.
    op.execute(
        sa.text(
            f"UPDATE {table} SET {column} = substr({column}, 1, 10) "
            f"WHERE typeof({column}) = 'text' AND length({column}) > 10 "
            f"AND substr({column}, 5, 1) = '-' AND substr({column}, 8, 1) = '-'"
        )
    )


def upgrade() -> None:
    targets = {
        "chapters": ("released_at", "downloaded_at", "translated_at", "published_at"),
        "series": ("next_release_date", "next_release_announced_date", "release_poll_date"),
    }
    for table, names in targets.items():
        if not _has_table(table):
            continue
        existing = _columns(table)
        for name in names:
            if name in existing:
                _normalize_date_column(table, name)


def downgrade() -> None:
    # Нормализация данных необратима, но исходное состояние и было ошибочным.
    pass
