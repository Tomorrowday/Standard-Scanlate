"""Пересчёт статусов и связей всех существующих глав (dry-run по умолчанию)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scanlate.library.lifecycle import reconcile_chapter_statuses  # noqa: E402
from scanlate.tracker.config import Config  # noqa: E402
from scanlate.tracker.db import Database  # noqa: E402
from scanlate.tracker.library import resolve_library_root  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Применить изменения (иначе dry-run)")
    args = parser.parse_args()
    config = Config.from_env()
    db = Database(config.db_url)
    try:
        with db.session() as session:
            root = resolve_library_root(session, config)
            report = reconcile_chapter_statuses(session, root, apply=args.apply)
    finally:
        db.dispose()
    print(json.dumps({k: report[k] for k in ("apply", "chapters_total", "chapters_changed", "summary")}, ensure_ascii=False, indent=2))
    if not args.apply:
        print("Dry-run: изменения не применялись.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
