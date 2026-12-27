"""custom text stroke color

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-27 13:00:00.000000

Добавляет ``text_blocks.stroke_color`` — пользовательский цвет обводки текста.
NULL означает автоматический контраст к цвету заливки.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def _table_columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {
        row[1]
        for row in bind.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    }


def upgrade() -> None:
    block_columns = _table_columns("text_blocks")
    if "stroke_color" not in block_columns:
        op.add_column(
            "text_blocks",
            sa.Column("stroke_color", sa.Text(), nullable=True),
        )


def downgrade() -> None:
    block_columns = _table_columns("text_blocks")
    if "stroke_color" in block_columns:
        with op.batch_alter_table("text_blocks") as batch:
            batch.drop_column("stroke_color")
