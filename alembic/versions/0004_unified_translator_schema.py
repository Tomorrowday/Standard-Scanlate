"""unified translator schema

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16 12:00:00.000000

Единая БД `data/scanlate.db`: канонические `series`/`chapters` трекера и
таблицы переводчика с сохранением legacy-ID.

  * `translator_titles.id` — старый `titles.id`, привязан к `series.id`
    через `canonical_series_id`;
  * `translator_chapters.id` — старый `chapters.id`, привязан к `chapters.id`
    через `canonical_chapter_id`;
  * `pages`, `text_blocks`, `glossary`, `global_settings` — без изменения
    legacy-семантики ID (страницы ссылаются на `translator_chapters.id`).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'translator_titles',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('canonical_series_id', sa.Integer(), nullable=False),
        sa.Column('name', sa.Text(), nullable=False),
        sa.Column('folder_path', sa.Text(), nullable=False),
        sa.Column('description', sa.Text(), server_default=sa.text("''")),
        sa.Column('default_font_size', sa.Integer(), server_default=sa.text('14')),
        sa.Column('detector_model', sa.Text(), server_default=sa.text("'yolo_manga.pt'")),
        sa.Column('clean_model', sa.Text(), server_default=sa.text("'anime-manga-big-lama.pt'")),
        sa.Column('detect_conf', sa.Float(), server_default=sa.text('0.25')),
        sa.Column('auto_oval_bubble', sa.Integer(), server_default=sa.text('1')),
        sa.Column('default_padding', sa.Text(), server_default=sa.text("'safe'")),
        sa.Column('default_hyphenation', sa.Integer(), server_default=sa.text('1')),
        sa.Column('font_bubble', sa.Text(), server_default=sa.text("'v_CCFaceFront'")),
        sa.Column('font_thought', sa.Text(), server_default=sa.text("'v_CCFaceFront'")),
        sa.Column('font_sfx', sa.Text(), server_default=sa.text("'v_Mighty Zeo 2.0'")),
        sa.Column('created_at', sa.Text(), server_default=sa.text('CURRENT_TIMESTAMP')),
        sa.ForeignKeyConstraint(['canonical_series_id'], ['series.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('canonical_series_id'),
        sqlite_autoincrement=True,
    )

    op.create_table(
        'translator_chapters',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('canonical_chapter_id', sa.Integer(), nullable=False),
        sa.Column('title_id', sa.Integer(), nullable=False),
        sa.Column('volume_number', sa.Text(), server_default=sa.text("'1'")),
        sa.Column('chapter_number', sa.Text(), nullable=False),
        sa.Column('folder_path', sa.Text(), nullable=True),
        sa.Column('work_seconds', sa.Integer(), server_default=sa.text('0')),
        sa.Column('timer_started_at', sa.Integer(), nullable=True),
        sa.Column('timer_last_seen_at', sa.Integer(), nullable=True),
        sa.Column('cached_replicas_count', sa.Integer(), nullable=True),
        sa.Column('cached_words_count', sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(['canonical_chapter_id'], ['chapters.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['title_id'], ['translator_titles.id'], ondelete='CASCADE'),
        sa.UniqueConstraint('canonical_chapter_id'),
        sqlite_autoincrement=True,
    )
    op.create_index('idx_translator_chapters_title', 'translator_chapters', ['title_id'], unique=False)

    op.create_table(
        'pages',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('chapter_id', sa.Integer(), nullable=True),
        sa.Column('page_number', sa.Integer(), nullable=True),
        sa.Column('file_path', sa.Text(), nullable=False),
        sa.Column('clean_path', sa.Text(), nullable=True),
        sa.Column('panels_json', sa.Text(), server_default=sa.text("'[]'")),
        sa.Column('status', sa.Text(), server_default=sa.text("'raw'")),
        sa.ForeignKeyConstraint(['chapter_id'], ['translator_chapters.id'], ondelete='CASCADE'),
        sqlite_autoincrement=True,
    )
    op.create_index('idx_pages_chapter', 'pages', ['chapter_id'], unique=False)

    op.create_table(
        'text_blocks',
        sa.Column('id', sa.Text(), primary_key=True),
        sa.Column('page_id', sa.Integer(), nullable=True),
        sa.Column('x', sa.Float(), nullable=True),
        sa.Column('y', sa.Float(), nullable=True),
        sa.Column('width', sa.Float(), nullable=True),
        sa.Column('height', sa.Float(), nullable=True),
        sa.Column('rotation', sa.Float(), server_default=sa.text('0.0')),
        sa.Column('jap_text', sa.Text(), server_default=sa.text("''")),
        sa.Column('rus_text', sa.Text(), server_default=sa.text("''")),
        sa.Column('speaker', sa.Text(), server_default=sa.text("''")),
        sa.Column('order_index', sa.Integer(), server_default=sa.text('0')),
        sa.Column('font_size', sa.Integer(), nullable=True),
        sa.Column('font_family', sa.Text(), server_default=sa.text("'v_CCFaceFront'")),
        sa.Column('is_bold', sa.Integer(), server_default=sa.text('0')),
        sa.Column('is_italic', sa.Integer(), server_default=sa.text('0')),
        sa.Column('is_uppercase', sa.Integer(), server_default=sa.text('0')),
        sa.Column('has_stroke', sa.Integer(), server_default=sa.text('0')),
        sa.Column('text_color', sa.Text(), server_default=sa.text("'black'")),
        sa.Column('shape', sa.Text(), server_default=sa.text("'rect'")),
        sa.Column('padding_mode', sa.Text(), server_default=sa.text("'safe'")),
        sa.Column('min_hyphens', sa.Integer(), server_default=sa.text('1')),
        sa.Column('status', sa.Text(), server_default=sa.text("'new'")),
        sa.Column('class_id', sa.Integer(), server_default=sa.text('0')),
        sa.ForeignKeyConstraint(['page_id'], ['pages.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_text_blocks_page', 'text_blocks', ['page_id'], unique=False)

    op.create_table(
        'glossary',
        sa.Column('id', sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column('title_id', sa.Integer(), nullable=False),
        sa.Column('jap_word', sa.Text(), nullable=False),
        sa.Column('rus_word', sa.Text(), nullable=False),
        sa.Column('context', sa.Text(), server_default=sa.text("''")),
        sa.ForeignKeyConstraint(['title_id'], ['translator_titles.id'], ondelete='CASCADE'),
        sqlite_autoincrement=True,
    )
    op.create_index('idx_glossary_title', 'glossary', ['title_id'], unique=False)

    op.create_table(
        'global_settings',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('default_font_size', sa.Integer(), server_default=sa.text('14')),
        sa.Column('detector_model', sa.Text(), server_default=sa.text("'yolo_manga.pt'")),
        sa.Column('clean_model', sa.Text(), server_default=sa.text("'anime-manga-big-lama.pt'")),
        sa.Column('detect_conf', sa.Float(), server_default=sa.text('0.25')),
        sa.Column('auto_oval_bubble', sa.Integer(), server_default=sa.text('1')),
        sa.Column('default_padding', sa.Text(), server_default=sa.text("'safe'")),
        sa.Column('default_hyphenation', sa.Integer(), server_default=sa.text('1')),
        sa.Column('default_stroke', sa.Integer(), server_default=sa.text('0')),
        sa.Column('font_bubble', sa.Text(), server_default=sa.text("'v_CCFaceFront'")),
        sa.Column('font_thought', sa.Text(), server_default=sa.text("'v_CCFaceFront'")),
        sa.Column('font_sfx', sa.Text(), server_default=sa.text("'v_Mighty Zeo 2.0'")),
        sa.Column('lama_precision', sa.Text(), server_default=sa.text("'fp32'")),
        sa.Column('lama_downscale', sa.Integer(), server_default=sa.text('0')),
        sa.Column('show_sfx', sa.Integer(), server_default=sa.text('0')),
        sa.Column('dict_nlp_mode', sa.Text(), server_default=sa.text("'auto'")),
        sa.Column('ocr_model', sa.Text(), server_default=sa.text("'manga-ocr-base'")),
        sa.Column('export_format', sa.Text(), server_default=sa.text("'png'")),
        sa.Column('brush_model', sa.Text(), server_default=sa.text("'opencv'")),
        sa.Column('brush_threshold', sa.Float(), server_default=sa.text('0.5')),
        sa.Column('brush_extra_dilate', sa.Integer(), server_default=sa.text('0')),
        sa.Column('brush_max_side', sa.Integer(), server_default=sa.text('512')),
        sa.Column('auto_reshape_free_text', sa.Integer(), server_default=sa.text('0')),
        sa.Column('free_text_aspect_ratio', sa.Float(), server_default=sa.text('1.5')),
        sa.Column('auto_angle_bubble', sa.Integer(), server_default=sa.text('0')),
        sa.Column('auto_angle_thought', sa.Integer(), server_default=sa.text('0')),
        sa.Column('auto_angle_free_text', sa.Integer(), server_default=sa.text('0')),
        sa.Column('auto_angle_sfx', sa.Integer(), server_default=sa.text('0')),
    )


def downgrade() -> None:
    op.drop_table('global_settings')
    op.drop_index('idx_glossary_title', table_name='glossary')
    op.drop_table('glossary')
    op.drop_index('idx_text_blocks_page', table_name='text_blocks')
    op.drop_table('text_blocks')
    op.drop_index('idx_pages_chapter', table_name='pages')
    op.drop_table('pages')
    op.drop_index('idx_translator_chapters_title', table_name='translator_chapters')
    op.drop_table('translator_chapters')
    op.drop_table('translator_titles')
