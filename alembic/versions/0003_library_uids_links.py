"""library uids, links and stage states

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 00:00:00.000000
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('series', schema=None) as batch_op:
        batch_op.add_column(sa.Column('uid', sa.String(length=36), nullable=True))
    with op.batch_alter_table('chapters', schema=None) as batch_op:
        batch_op.add_column(sa.Column('uid', sa.String(length=36), nullable=True))

    op.create_index('ix_series_uid', 'series', ['uid'], unique=True)
    op.create_index('ix_chapters_uid', 'chapters', ['uid'], unique=True)

    op.create_table(
        'series_links',
        sa.Column('series_uid', sa.String(length=36), nullable=False),
        sa.Column('tracker_series_id', sa.Integer(), nullable=False),
        sa.Column('translator_title_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['tracker_series_id'], ['series.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('series_uid'),
        sa.UniqueConstraint('tracker_series_id'),
        sa.UniqueConstraint('translator_title_id'),
    )

    op.create_table(
        'chapter_links',
        sa.Column('chapter_uid', sa.String(length=36), nullable=False),
        sa.Column('series_uid', sa.String(length=36), nullable=False),
        sa.Column('tracker_chapter_id', sa.Integer(), nullable=False),
        sa.Column('translator_chapter_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['series_uid'], ['series_links.series_uid'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['tracker_chapter_id'], ['chapters.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('chapter_uid'),
        sa.UniqueConstraint('tracker_chapter_id'),
        sa.UniqueConstraint('translator_chapter_id'),
    )
    op.create_index('ix_chapter_links_series_uid', 'chapter_links', ['series_uid'], unique=False)

    op.create_table(
        'stage_states',
        sa.Column('chapter_uid', sa.String(length=36), nullable=False),
        sa.Column('stage', sa.String(length=32), nullable=False),
        sa.Column('state', sa.String(length=32), nullable=False),
        sa.Column('source_fingerprint', sa.String(length=128), nullable=True),
        sa.Column('details_json', sa.Text(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint('chapter_uid', 'stage'),
    )


def downgrade() -> None:
    op.drop_table('stage_states')
    op.drop_index('ix_chapter_links_series_uid', table_name='chapter_links')
    op.drop_table('chapter_links')
    op.drop_table('series_links')
    op.drop_index('ix_series_uid', table_name='series')
    op.drop_index('ix_chapters_uid', table_name='chapters')
    with op.batch_alter_table('chapters', schema=None) as batch_op:
        batch_op.drop_column('uid')
    with op.batch_alter_table('series', schema=None) as batch_op:
        batch_op.drop_column('uid')
