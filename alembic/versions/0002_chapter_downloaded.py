"""chapter downloaded milestone

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-15 18:30:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('chapters', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('downloaded', sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch_op.add_column(sa.Column('downloaded_at', sa.Date(), nullable=True))

    # Существующие переведённые/выложенные главы (и главы с готовым raw)
    # логично сразу считать скачанными.
    op.execute(
        """
        UPDATE chapters
        SET downloaded = 1,
            downloaded_at = COALESCE(translated_at, released_at, published_at, DATE(raw_downloaded_at))
        WHERE translated = 1 OR published = 1 OR raw_status = 'ready'
        """
    )


def downgrade() -> None:
    with op.batch_alter_table('chapters', schema=None) as batch_op:
        batch_op.drop_column('downloaded_at')
        batch_op.drop_column('downloaded')
