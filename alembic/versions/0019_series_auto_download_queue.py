"""series auto download queue

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-31 19:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0019"
down_revision = "0018"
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


def upgrade() -> None:
    if _has_table("series"):
        cols = _columns("series")
        if "auto_download_queue" not in cols:
            op.add_column("series", sa.Column("auto_download_queue", sa.Text(), nullable=True))


def downgrade() -> None:
    if _has_table("series"):
        cols = _columns("series")
        if "auto_download_queue" in cols:
            with op.batch_alter_table("series") as batch:
                batch.drop_column("auto_download_queue")
