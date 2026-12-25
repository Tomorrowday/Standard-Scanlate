"""hanging punctuation settings and per-block flag

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-25 12:00:00.000000

Добавляет:
  * ``global_settings.hanging_punctuation`` — глобальный тоггл свешивания знаков;
  * ``global_settings.hanging_punctuation_max_chars`` — максимум знаков подряд
    с одного края, которые не учитываются при центрировании;
  * ``text_blocks.hanging_punctuation`` — выключение свешивания для отдельной фразы.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def _table_columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {
        row[1]
        for row in bind.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    }


def upgrade() -> None:
    global_columns = _table_columns("global_settings")
    if "hanging_punctuation" not in global_columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "hanging_punctuation",
                sa.Integer(),
                server_default=sa.text("1"),
            ),
        )
    if "hanging_punctuation_max_chars" not in global_columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "hanging_punctuation_max_chars",
                sa.Integer(),
                server_default=sa.text("1"),
            ),
        )

    block_columns = _table_columns("text_blocks")
    if "hanging_punctuation" not in block_columns:
        op.add_column(
            "text_blocks",
            sa.Column(
                "hanging_punctuation",
                sa.Integer(),
                server_default=sa.text("1"),
            ),
        )


def downgrade() -> None:
    global_columns = _table_columns("global_settings")
    for column in ("hanging_punctuation", "hanging_punctuation_max_chars"):
        if column in global_columns:
            with op.batch_alter_table("global_settings") as batch:
                batch.drop_column(column)
    block_columns = _table_columns("text_blocks")
    if "hanging_punctuation" in block_columns:
        with op.batch_alter_table("text_blocks") as batch:
            batch.drop_column("hanging_punctuation")
