"""alternate official source for a series

Revision ID: 0018
Revises: 0017
Create Date: 2026-12-31 18:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0018"
down_revision = "0017"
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
        if "alternate_source_url" not in cols:
            op.add_column("series", sa.Column("alternate_source_url", sa.String(length=1000), nullable=True))
        if "alternate_platform" not in cols:
            op.add_column("series", sa.Column("alternate_platform", sa.String(length=32), nullable=True))
    if _has_table("chapters"):
        cols = _columns("chapters")
        if "fallback_url" not in cols:
            op.add_column("chapters", sa.Column("fallback_url", sa.String(length=1000), nullable=True))


def downgrade() -> None:
    if _has_table("chapters"):
        cols = _columns("chapters")
        if "fallback_url" in cols:
            with op.batch_alter_table("chapters") as batch:
                batch.drop_column("fallback_url")
    if _has_table("series"):
        cols = _columns("series")
        with op.batch_alter_table("series") as batch:
            for name in ("alternate_platform", "alternate_source_url"):
                if name in cols:
                    batch.drop_column(name)
