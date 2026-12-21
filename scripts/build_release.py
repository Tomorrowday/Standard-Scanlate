"""Сборка release-архива Standard Scanlate для GitHub Releases.

Архив содержит исходники, зависимости и уже собранные фронтенды
(frontend/web/dist и frontend/translator_ui/out), но не содержит
пользовательские данные, модели, .env и окружения.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from scanlate import __version__  # noqa: E402

EXCLUDED_DIRS = {
    ".git",
    ".github",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".next",
    ".idea",
    ".vscode",
    ".kilo",
    "data",
    "models",
    "weights",
    "fonts",
    "tools",
    "logs",
    "projects",
    "output",
    "library",
    "Ultralytics",
    "test_data",
    "repomix",
    "tests",
    "dist",
    "release",
    "build",
    "*.egg-info",
}
EXCLUDED_FILES = {
    ".env",
    ".env.local",
    "Thumbs.db",
    ".DS_Store",
}
EXCLUDED_RELATIVE_FILES = {
    "docs/RELEASING.md",
    "docs/todo.txt",
    "frontend/translator_ui/tsconfig.tsbuildinfo",
    "frontend/translator_ui/pnpm-lock.yaml",
    "frontend/translator_ui/pnpm-workspace.yaml",
}
# В release-архиве из scripts/ нужны только файлы, которые запускает start.bat.
RELEASE_SCRIPTS = {
    "scripts/ensure_uv.bat",
    "scripts/run_scanlate.bat",
}
EXCLUDED_SUFFIXES = {
    ".pyc",
    ".pyo",
    ".pyd",
    ".tmp",
    ".log",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".bundle",
    ".tsbuildinfo",
}
# Собранные фронтенды лежат в игнорируемых git папках, но нужны пользователям
# release-архива (чтобы им не требовался Node.js).
INCLUDED_BUILD_DIRS = {
    "frontend/web/dist",
    "frontend/translator_ui/out",
}


def _is_excluded_dir(relative: str, name: str) -> bool:
    if name in EXCLUDED_DIRS:
        return True
    if relative in INCLUDED_BUILD_DIRS:
        return False
    if relative.endswith(".egg-info"):
        return True
    return False


def collect_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(root).as_posix()
        parts = relative.split("/")
        excluded = False
        # Проверяем все родительские папки, но разрешаем INCLUDED_BUILD_DIRS.
        for index in range(len(parts) - 1):
            parent_rel = "/".join(parts[: index + 1])
            if parent_rel in INCLUDED_BUILD_DIRS:
                continue
            if _is_excluded_dir(parent_rel, parts[index]):
                excluded = True
                break
        if excluded:
            continue
        if path.name in EXCLUDED_FILES or path.name.startswith(".env.") and path.name != ".env.example":
            continue
        if relative in EXCLUDED_RELATIVE_FILES:
            continue
        if relative.startswith("scripts/") and relative not in RELEASE_SCRIPTS:
            continue
        if path.suffix.lower() in EXCLUDED_SUFFIXES:
            continue
        if path.name == ".update_tmp" or path.name.endswith(".update_tmp"):
            continue
        files.append(path)
    return files


def build_release(output_dir: Path, version: str, *, allow_missing_frontends: bool = False) -> tuple[Path, Path]:
    root = ROOT
    required_frontends = [
        root / "frontend" / "web" / "dist" / "index.html",
        root / "frontend" / "translator_ui" / "out" / "index.html",
    ]
    missing = [str(path.relative_to(root)) for path in required_frontends if not path.is_file()]
    if missing and not allow_missing_frontends:
        raise SystemExit(
            "Не собраны фронтенды: "
            + ", ".join(missing)
            + ". Выполните `npm run install:frontend && npm run build` или передайте --allow-missing-frontends."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    archive_name = f"Standard-Scanlate-v{version}.zip"
    archive_path = output_dir / archive_name
    temp_path = output_dir / (archive_name + ".part")
    if temp_path.exists():
        temp_path.unlink()

    files = collect_files(root)
    with zipfile.ZipFile(temp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in files:
            relative = path.relative_to(root).as_posix()
            zf.write(path, relative)
    temp_path.replace(archive_path)

    digest = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    checksum_path = output_dir / (archive_name + ".sha256")
    checksum_path.write_text(f"{digest}  {archive_name}\n", encoding="utf-8")
    return archive_path, checksum_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Сборка release-архива Standard Scanlate")
    parser.add_argument("--output-dir", default="release", help="Папка для архива (по умолчанию release/)")
    parser.add_argument("--version", default=None, help="Версия/тег релиза (например v0.1.0)")
    parser.add_argument("--allow-missing-frontends", action="store_true")
    args = parser.parse_args(argv)

    version = (args.version or __version__).strip()
    normalized = version.lstrip("vV")
    if normalized and normalized != __version__:
        print(
            f"Ошибка: версия релиза {version!r} не совпадает с src/scanlate/__init__.py (__version__={__version__!r})",
            file=sys.stderr,
        )
        return 1
    archive, checksum = build_release(
        Path(args.output_dir),
        normalized,
        allow_missing_frontends=args.allow_missing_frontends,
    )
    print(f"Архив: {archive} ({archive.stat().st_size / (1024 * 1024):.1f} МБ)")
    print(f"SHA-256: {checksum}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
