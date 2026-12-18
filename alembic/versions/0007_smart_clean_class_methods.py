"""smart clean class methods

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-16 22:00:00.000000

Добавляет в ``global_settings`` флаги метода клина в умном режиме (Auto)
для каждого класса баблов: 0 — речь, 1 — мысли, 2 — Free-Text, 3 — SFX.
1 — LaMa (inpainting), 0 — White (заливка белым).

Значения по умолчанию сохраняют прежнее поведение:
речь/мысли — White (0), Free-Text/SFX — LaMa (1).
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("clean_lama_bubble", 0),
    ("clean_lama_thought", 0),
    ("clean_lama_free_text", 1),
    ("clean_lama_sfx", 1),
)


def upgrade() -> None:
    bind = op.get_bind()
    columns = {
        row[1]
        for row in bind.exec_driver_sql("PRAGMA table_info(global_settings)").fetchall()
    }
    for name, default in _COLUMNS:
        if name not in columns:
            op.add_column(
                "global_settings",
                sa.Column(name, sa.Integer(), server_default=sa.text(str(default))),
            )


def downgrade() -> None:
    with op.batch_alter_table("global_settings") as batch:
        for name, _default in reversed(_COLUMNS):
            batch.drop_column(name)
