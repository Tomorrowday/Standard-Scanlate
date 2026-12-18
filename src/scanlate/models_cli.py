"""CLI для проверки и загрузки моделей Standard Scanlate.

Примеры:
    uv run python -m scanlate.models_cli list
    uv run python -m scanlate.models_cli status
    uv run python -m scanlate.models_cli download detect-bubble-v3.3
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from scanlate.models_catalog import download_model, list_models, models_root, required_missing


def _project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def _print_table(items: list[dict]) -> None:
    print(f"Папка моделей: {models_root(_project_root())}\n")
    for item in items:
        mark = {"ready": "[OK]", "partial": "[~ ]", "missing": "[  ]"}.get(item["status"], "[??]")
        req = "обязательно" if item["required"] else "опционально"
        size = f"{item['size_bytes'] / (1024 * 1024):.1f} МБ" if item["size_bytes"] else "—"
        print(f"{mark} {item['id']:<28} {item['kind']:<9} {req:<12} {size:<12} {item['path']}")
        if item["status"] != "ready":
            if item.get("missing_files"):
                print(f"       не хватает: {', '.join(item['missing_files'])}")
            if item.get("size_hint"):
                print(f"       ожидаемый размер: {item['size_hint']}")
            if item.get("repo_url"):
                print(f"       источник: {item['repo_url']}")
            if item.get("command"):
                print(f"       команда: {item['command']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Модели Standard Scanlate")
    parser.add_argument("--models-dir", default=None, help="Переопределить папку models")
    parser.add_argument("--json", action="store_true", help="Вывести JSON")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("list", help="Показать все модели и статус")
    sub.add_parser("status", help="Проверить обязательные модели (код 1, если чего-то нет)")
    download_p = sub.add_parser("download", help="Скачать модель из каталога")
    download_p.add_argument("model_id")

    args = parser.parse_args(argv)
    command = args.command or "list"
    base = _project_root()
    models_dir = args.models_dir

    if command == "download":
        try:
            result = download_model(args.model_id, base, models_dir=models_dir)
        except Exception as exc:
            print(f"Ошибка: {exc}", file=sys.stderr)
            return 1
        if args.json:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(f"{args.model_id}: {result['status']} ({result['path']})")
        return 0 if result["installed"] else 1

    items = list_models(base, models_dir=models_dir)
    if args.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
    else:
        _print_table(items)
    if command == "status":
        missing = required_missing(base, models_dir=models_dir)
        if missing and not args.json:
            print("\nНе хватает обязательных моделей: " + ", ".join(item["id"] for item in missing))
        return 1 if missing else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
