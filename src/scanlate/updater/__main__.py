"""CLI обновлений: python -m scanlate.updater <auto|check|download|apply-pending>."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .core import (
    apply_pending_update,
    auto_update,
    check_for_update,
    download_and_stage_update,
    get_pending,
    project_root,
    read_last_update,
)


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass
    parser = argparse.ArgumentParser(description="Автообновление Standard Scanlate")
    parser.add_argument("--root", default=None, help="Корень проекта (по умолчанию определяется автоматически)")
    sub = parser.add_subparsers(dest="command")

    auto_p = sub.add_parser("auto", help="Проверить и применить обновление (для start.bat)")
    auto_p.add_argument("--json", action="store_true")
    check_p = sub.add_parser("check", help="Только проверить наличие обновления")
    check_p.add_argument("--force", action="store_true")
    download_p = sub.add_parser("download", help="Скачать обновление (без установки)")
    sub.add_parser("apply-pending", help="Применить ранее скачанное обновление")
    sub.add_parser("status", help="Показать pending/last update")

    args = parser.parse_args(argv)
    root: Path = project_root(args.root)
    command = args.command or "status"

    if command == "auto":
        result = auto_update(root)
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    if command == "check":
        info = check_for_update(root, force=args.force)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0 if not info.get("error") else 1
    if command == "download":
        try:
            pending = download_and_stage_update(root)
            print(json.dumps(pending, ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
    if command == "apply-pending":
        try:
            summary = apply_pending_update(root)
            print(json.dumps(summary, ensure_ascii=False, indent=2))
            return 0
        except Exception as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
    if command == "status":
        payload = {
            "current_version": __import__("scanlate").__version__,
            "root": str(root),
            "pending": get_pending(root),
            "last_update": read_last_update(root),
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
