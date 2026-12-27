"""line height setting

Revision ID: 0013
Revises: 0012
Create Date: 2026-12-27 12:00:00.000000

Добавляет ``global_settings.line_height`` — множитель межстрочного интервала
для превью и запекания (по умолчанию 1.15 — прежнее поведение).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0013"
down_revision = "0012"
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
    if "line_height" not in global_columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "line_height",
                sa.Float(),
                server_default=sa.text("1.15"),
            ),
        )


def downgrade() -> None:
    global_columns = _table_columns("global_settings")
    if "line_height" in global_columns:
        with op.batch_alter_table("global_settings") as batch:
            batch.drop_column("line_height")
