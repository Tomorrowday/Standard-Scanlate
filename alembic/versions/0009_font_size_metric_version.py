"""font size metric version

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-21 19:00:00.000000

Добавляет ``global_settings.font_size_metric_version`` — версию алгоритма
замера кегля оригинала. При её отставании от актуальной ``init_db()``
сбрасывает старые ``text_blocks.original_font_size`` для пересчёта.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {
        row[1]
        for row in bind.exec_driver_sql("PRAGMA table_info(global_settings)").fetchall()
    }
    if "font_size_metric_version" not in columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "font_size_metric_version",
                sa.Integer(),
                server_default=sa.text("0"),
            ),
        )


def downgrade() -> None:
    with op.batch_alter_table("global_settings") as batch:
        batch.drop_column("font_size_metric_version")
