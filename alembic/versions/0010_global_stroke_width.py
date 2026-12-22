"""global stroke width

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-22 12:00:00.000000

Добавляет ``global_settings.stroke_width`` — толщину обводки текста
в пикселях базовой страницы 1200px (общая для превью и запекания).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {
        row[1]
        for row in bind.exec_driver_sql("PRAGMA table_info(global_settings)").fetchall()
    }
    if "stroke_width" not in columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "stroke_width",
                sa.Float(),
                server_default=sa.text("2.0"),
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("global_settings") as batch:
        batch.drop_column("stroke_width")
