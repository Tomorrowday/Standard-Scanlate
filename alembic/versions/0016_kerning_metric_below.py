"""per-font metric kerning threshold

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-30 01:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def _table_columns(table: str) -> set[str]:
    bind = op.get_bind()
    return {
        row[1]
        for row in bind.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    }


def upgrade() -> None:
    if "global_settings" not in {
        row[0]
        for row in op.get_bind().exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }:
        return
    columns = _table_columns("global_settings")
    if "kerning_metric_below" not in columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "kerning_metric_below",
                sa.Text(),
                server_default=sa.text("'{}'"),
            ),
        )


def downgrade() -> None:
    columns = _table_columns("global_settings")
    if "kerning_metric_below" in columns:
        with op.batch_alter_table("global_settings") as batch:
            batch.drop_column("kerning_metric_below")
