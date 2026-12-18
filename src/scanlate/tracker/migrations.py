from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from alembic.script import ScriptDirectory

from scanlate.updater.core import backup_sqlite_db

BASE_DIR = Path(__file__).resolve().parents[3]


def _sqlite_path(db_url: str) -> Path | None:
    if not db_url.startswith("sqlite:///"):
        return None
    raw = db_url[len("sqlite:///"):]
    if not raw or raw == ":memory:" or raw.startswith("file:"):
        return None
    path = Path(raw)
    if not path.is_absolute():
        path = (BASE_DIR / path).resolve()
    return path


def _current_revision(db_path: Path) -> str | None:
    if not db_path.is_file() or db_path.stat().st_size == 0:
        return None
    try:
        connection = sqlite3.connect(str(db_path))
        try:
            table = connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='alembic_version'"
            ).fetchone()
            if not table:
                return None
            row = connection.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
            return str(row[0]) if row else None
        finally:
            connection.close()
    except sqlite3.Error:
        return None


def _head_revision(alembic_config: AlembicConfig) -> str | None:
    try:
        script = ScriptDirectory.from_config(alembic_config)
        heads = script.get_heads()
        return heads[0] if len(heads) == 1 else None
    except Exception:
        return None


def backup_before_migration(db_url: str, alembic_config: AlembicConfig) -> Path | None:
    """Перед применением миграций делает бэкап существующей SQLite-базы."""
    db_path = _sqlite_path(db_url)
    if db_path is None or not db_path.is_file() or db_path.stat().st_size == 0:
        return None
    current = _current_revision(db_path)
    head = _head_revision(alembic_config)
    if current is not None and head is not None and current == head:
        return None
    backups_dir = db_path.parent / "backups" / "migrations"
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    target = backups_dir / f"scanlate_{stamp}_from_{current or 'unversioned'}.db"
    return backup_sqlite_db(db_path, target)


def run_migrations(db_url: str) -> None:
    alembic_config = AlembicConfig(str(BASE_DIR / "alembic.ini"))
    alembic_config.set_main_option("script_location", str(BASE_DIR / "alembic"))
    alembic_config.set_main_option("sqlalchemy.url", db_url.replace("%", "%%"))
    backup_before_migration(db_url, alembic_config)
    command.upgrade(alembic_config, "head")
