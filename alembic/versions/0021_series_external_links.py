"""consolidate external reader links and add shikimori link

Revision ID: 0021
Revises: 0020
Create Date: 2027-01-01 13:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0021"
down_revision = "0020"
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
    if "lib_url" not in cols:
        op.add_column("series", sa.Column("lib_url", sa.String(length=1000), nullable=True))
    if "shikimori_url" not in cols:
        op.add_column("series", sa.Column("shikimori_url", sa.String(length=1000), nullable=True))

    old_cols = [name for name in ("mangalib_url", "hentailib_url", "slashlib_url") if name in cols]
    if old_cols:
        bind = op.get_bind()
        rows = bind.exec_driver_sql(
            "SELECT id, mangalib_url, hentailib_url, slashlib_url FROM series "
            "WHERE mangalib_url IS NOT NULL OR hentailib_url IS NOT NULL OR slashlib_url IS NOT NULL"
        ).fetchall()
        for row in rows:
            value = row[1] or row[2] or row[3]
            if value:
                bind.exec_driver_sql(
                    "UPDATE series SET lib_url = ? WHERE id = ? AND (lib_url IS NULL OR lib_url = '')",
                    (value, row[0]),
                )
        with op.batch_alter_table("series") as batch:
            for name in old_cols:
                batch.drop_column(name)


def downgrade() -> None:
    if not _has_table("series"):
        return
    cols = _columns("series")
    for name in ("mangalib_url", "hentailib_url", "slashlib_url"):
        if name not in cols:
            op.add_column("series", sa.Column(name, sa.String(length=1000), nullable=True))
    if "lib_url" in cols:
        bind = op.get_bind()
        bind.exec_driver_sql(
            "UPDATE series SET mangalib_url = lib_url "
            "WHERE mangalib_url IS NULL AND lib_url IS NOT NULL AND lib_url != ''"
        )
    with op.batch_alter_table("series") as batch:
        for name in ("lib_url", "shikimori_url"):
            if name in cols:
                batch.drop_column(name)
