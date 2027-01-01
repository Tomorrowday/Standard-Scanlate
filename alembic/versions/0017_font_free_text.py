"""separate free text font from sfx font

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-31 12:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0017"
down_revision = "0016"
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
    if "font_free_text" not in columns:
        op.add_column(
            "global_settings",
            sa.Column(
                "font_free_text",
                sa.Text(),
                server_default=sa.text("'v_CCFaceFront'"),
            ),
        )


def downgrade() -> None:
    columns = _table_columns("global_settings")
    if "font_free_text" in columns:
        with op.batch_alter_table("global_settings") as batch:
            batch.drop_column("font_free_text")
