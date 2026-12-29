"""autodownload, release polling and typeset options

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-29 12:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0015"
down_revision = "0014"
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
        if "auto_download_new" not in cols:
            op.add_column(
                "series",
                sa.Column("auto_download_new", sa.Boolean(), nullable=False, server_default=sa.text("0")),
            )
        if "release_poll_date" not in cols:
            op.add_column("series", sa.Column("release_poll_date", sa.Date(), nullable=True))
        if "release_poll_started_at" not in cols:
            op.add_column("series", sa.Column("release_poll_started_at", sa.DateTime(), nullable=True))

    if _has_table("text_blocks"):
        cols = _columns("text_blocks")
        if "text_align" not in cols:
            op.add_column(
                "text_blocks",
                sa.Column("text_align", sa.Text(), nullable=True, server_default=sa.text("'center'")),
            )

    if _has_table("global_settings"):
        cols = _columns("global_settings")
        for name, ddl in (
            ("default_text_align", "TEXT DEFAULT 'center'"),
            ("kerning_mode", "TEXT DEFAULT 'optical'"),
            ("auto_font_size", "INTEGER DEFAULT 1"),
            ("fixed_font_size", "INTEGER DEFAULT 14"),
        ):
            if name not in cols:
                op.execute(f"ALTER TABLE global_settings ADD COLUMN {name} {ddl}")


def downgrade() -> None:
    if _has_table("series"):
        cols = _columns("series")
        with op.batch_alter_table("series") as batch:
            for name in ("release_poll_started_at", "release_poll_date", "auto_download_new"):
                if name in cols:
                    batch.drop_column(name)
    if _has_table("text_blocks"):
        cols = _columns("text_blocks")
        if "text_align" in cols:
            with op.batch_alter_table("text_blocks") as batch:
                batch.drop_column("text_align")
    if _has_table("global_settings"):
        cols = _columns("global_settings")
        with op.batch_alter_table("global_settings") as batch:
            for name in ("fixed_font_size", "auto_font_size", "kerning_mode", "default_text_align"):
                if name in cols:
                    batch.drop_column(name)
