"""series archive, custom sort order and external links

Revision ID: 0020
Revises: 0019
Create Date: 2027-01-01 12:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0020"
down_revision = "0019"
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
    if not _has_table("series"):
        return
    cols = _columns("series")
    if "archived" not in cols:
        op.add_column(
            "series",
            sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        )
    if "sort_order" not in cols:
        op.add_column(
            "series",
            sa.Column("sort_order", sa.Integer(), nullable=False, server_default=sa.text("0")),
        )
    for name in ("mangalib_url", "hentailib_url", "slashlib_url"):
        if name not in cols:
            op.add_column("series", sa.Column(name, sa.String(length=1000), nullable=True))


def downgrade() -> None:
    if _has_table("series"):
        cols = _columns("series")
        with op.batch_alter_table("series") as batch:
            for name in ("archived", "sort_order", "mangalib_url", "hentailib_url", "slashlib_url"):
                if name in cols:
                    batch.drop_column(name)
