"""Проверка целостности библиотеки: потерянные страницы, битые ссылки, дубли."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from scanlate.library.integrity import check_integrity  # noqa: E402
from scanlate.tracker.config import Config  # noqa: E402
from scanlate.tracker.db import Database  # noqa: E402
from scanlate.tracker.library import resolve_library_root  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.parse_args()
    config = Config.from_env()
    db = Database(config.db_url)
    try:
        with db.session() as session:
            root = resolve_library_root(session, config)
            report = check_integrity(session, root)
    finally:
        db.dispose()
    print(json.dumps({k: report[k] for k in ("ok", "issues_count", "errors_count", "warnings_count", "by_type")}, ensure_ascii=False, indent=2))
    for issue in report["issues"][:50]:
        print(f"[{issue['severity']}] {issue['type']}: {issue['message']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
