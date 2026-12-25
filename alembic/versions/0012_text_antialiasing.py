"""text antialiasing mode setting

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-26 12:00:00.000000

Добавляет:
  * ``global_settings.text_antialiasing`` — глобальный режим сглаживания краёв
    текста (none | sharp | crisp | strong | smooth), по умолчанию ``crisp``.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0012"
down_revision = "0011"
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
    if "text_antialiasing" not in global_columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "text_antialiasing",
                sa.Text(),
                server_default=sa.text("'crisp'"),
            ),
        )


def downgrade() -> None:
    global_columns = _table_columns("global_settings")
    if "text_antialiasing" in global_columns:
        with op.batch_alter_table("global_settings") as batch:
            batch.drop_column("text_antialiasing")
