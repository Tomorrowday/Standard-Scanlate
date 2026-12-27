from __future__ import annotations

import importlib.util
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location("build_release", ROOT / "scripts" / "build_release.py")
assert _SPEC is not None and _SPEC.loader is not None
build_release = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build_release)


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")


def test_collect_files_keeps_src_packages_with_runtime_names(tmp_path):
    included = [
        "src/scanlate/library/__init__.py",
        "src/scanlate/library/core.py",
        "src/scanlate/tracker/library.py",
        "src/scanlate/tracker/cleanlist/static/index.html",
        "frontend/web/dist/index.html",
        "frontend/translator_ui/out/index.html",
        "CHANGELOG.md",
        ".env.example",
        "docs/CLEANING.md",
        "scripts/check_vc_redist.ps1",
        "scripts/ensure_uv.bat",
        "scripts/run_scanlate.bat",
        "scripts/startup_help.ps1",
    ]
    excluded = [
        "library/series/page.jpg",
        "data/scanlate.db",
        "models/v3.3.pt",
        "fonts/MyFont.ttf",
        "tools/uv/uv.exe",
        "logs/app.log",
        "tests/test_x.py",
        "release/old.zip",
        "docs/RELEASING.md",
        "docs/todo.txt",
        "docs/todo.md",
        "docs/notes/plan.md",
        "docs/internal/plan.md",
        "docs/drafts/plan.md",
        ".env",
        ".venv/Lib/site-packages/foo.py",
        "frontend/web/node_modules/pkg/index.js",
        "frontend/translator_ui/.next/cache/x",
        "frontend/translator_ui/.vercel/output/x",
        "src/scanlate/__pycache__/x.pyc",
        "scripts/build_release.py",
        "src/scanlate/library/__init__.pyc",
    ]
    for relative in included + excluded:
        _touch(tmp_path / relative)

    got = {path.relative_to(tmp_path).as_posix() for path in build_release.collect_files(tmp_path)}

    for relative in included:
        assert relative in got
    for relative in excluded:
        assert relative not in got


def test_build_release_adds_base_prompt_to_user_data_path(tmp_path, monkeypatch):
    root = tmp_path / "root"
    prompt_source = root / build_release.RELEASE_PROMPT_SOURCE
    prompt_source.parent.mkdir(parents=True)
    prompt_source.write_text("base prompt\n", encoding="utf-8")
    for relative in (
        "frontend/web/dist/index.html",
        "frontend/translator_ui/out/index.html",
    ):
        _touch(root / relative)
    monkeypatch.setattr(build_release, "ROOT", root)

    archive, _checksum = build_release.build_release(tmp_path / "out", "1.0.0")

    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert build_release.RELEASE_PROMPT_ARCHIVE_PATH in names
        assert (
            zf.read(build_release.RELEASE_PROMPT_ARCHIVE_PATH)
            == prompt_source.read_bytes()
        )
