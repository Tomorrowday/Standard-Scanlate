"""volumes and characters

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-16 18:00:00.000000

Добавляет тома библиотеки (``volumes``) и персонажей тайтла (``characters``).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'volumes',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('uid', sa.String(length=36), nullable=True),
        sa.Column('series_id', sa.Integer(), nullable=False),
        sa.Column('number', sa.Float(), nullable=True),
        sa.Column('label', sa.String(length=500), nullable=False),
        sa.Column('folder_path', sa.String(length=2000), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['series_id'], ['series.id'], ondelete='CASCADE'),
    )
    op.create_index('ix_volumes_uid', 'volumes', ['uid'], unique=True)
    op.create_index('ix_volumes_series_id', 'volumes', ['series_id'], unique=False)
    op.create_index('ix_volumes_series', 'volumes', ['series_id'], unique=False)

    op.create_table(
        'characters',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('title_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('original_name', sa.Text(), server_default=sa.text("''")),
        sa.Column('description', sa.Text(), server_default=sa.text("''")),
        sa.Column('role', sa.Text(), server_default=sa.text("''")),
        sa.ForeignKeyConstraint(['title_id'], ['translator_titles.id'], ondelete='CASCADE'),
        sqlite_autoincrement=True,
    )
    op.create_index('idx_characters_title', 'characters', ['title_id'], unique=False)


def downgrade() -> None:
    op.drop_index('idx_characters_title', table_name='characters')
    op.drop_table('characters')
    op.drop_index('ix_volumes_series', table_name='volumes')
    op.drop_index('ix_volumes_series_id', table_name='volumes')
    op.drop_index('ix_volumes_uid', table_name='volumes')
    op.drop_table('volumes')
