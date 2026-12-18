"""Миграция глав библиотеки к канонической раскладке папки.

По умолчанию выполняется dry-run (ничего не меняется). Для применения:
    python scripts/migrate_chapters_structure.py --apply
Перед применением создаётся резервная копия БД и manifest операций в data/backups.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scanlate.library.migration import migrate_structure  # noqa: E402
from scanlate.tracker.config import Config  # noqa: E402
from scanlate.tracker.library import resolve_library_root  # noqa: E402
from scanlate.tracker.db import Database  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Применить изменения (иначе dry-run)")
    parser.add_argument("--db", default=None, help="Путь к единой БД (по умолчанию из Config)")
    parser.add_argument("--root", default=None, help="Корень библиотеки (по умолчанию из настроек)")
    args = parser.parse_args()

    config = Config.from_env()
    db_url = config.db_url
    if args.db:
        db_url = f"sqlite:///{Path(args.db).resolve()}"
    db_file = Path(db_url[len("sqlite:///"):]) if db_url.startswith("sqlite:///") else None
    if db_file is None:
        print("Поддерживается только файловая SQLite-БД", file=sys.stderr)
        return 2
    if args.root:
        root = Path(args.root).expanduser().resolve()
    else:
        db = Database(db_url)
        try:
            with db.session() as session:
                root = resolve_library_root(session, config)
        finally:
            db.dispose()
    report = migrate_structure(db_file, root, apply=args.apply)
    print(json.dumps(report["summary"], ensure_ascii=False, indent=2))
    if report.get("backup_dir"):
        print(f"Backup: {report['backup_dir']}")
    if not args.apply:
        print("Dry-run: изменения не применялись. Запустите с --apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
