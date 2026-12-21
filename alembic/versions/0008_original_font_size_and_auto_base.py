"""original font size and auto base toggle

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21 18:30:00.000000

Добавляет:
  * ``text_blocks.original_font_size`` — измеренный кегль оригинального текста
    (em в единицах базовой страницы 1200px, REAL, NULL если не измерили);
  * ``translator_titles.auto_font_scale_with_base`` — переключатель: умножать
    ли авто-кегль на базовый кегль тайтла (1 — да, 0 — строго по оригиналу).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _columns(bind, table: str) -> set[str]:
    return {
        row[1]
        for row in bind.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    }


def upgrade() -> None:
    bind = op.get_bind()
    if "original_font_size" not in _columns(bind, "text_blocks"):
        op.add_column(
            "text_blocks",
            sa.Column("original_font_size", sa.Float(), nullable=True),
        )
    if "auto_font_scale_with_base" not in _columns(bind, "translator_titles"):
        op.add_column(
            "translator_titles",
            sa.Column(
                "auto_font_scale_with_base",
                sa.Integer(),
                server_default=sa.text("1"),
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("text_blocks") as batch:
        batch.drop_column("original_font_size")
    with op.batch_alter_table("translator_titles") as batch:
        batch.drop_column("auto_font_scale_with_base")
