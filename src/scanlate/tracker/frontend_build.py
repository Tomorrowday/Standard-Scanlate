from __future__ import annotations

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from .errors import AppError

BUILD_TARGETS = (
    ("web", Path("frontend") / "web", "Основной интерфейс"),
    ("translator", Path("frontend") / "translator_ui", "Редактор перевода"),
)
BUILD_TIMEOUT_SECONDS = 600
OUTPUT_TAIL_CHARS = 4000

_build_lock = threading.Lock()


def _find_npm() -> str:
    names = ("npm.cmd", "npm") if os.name == "nt" else ("npm",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    raise AppError("npm не найден. Установите Node.js 20+ и перезапустите приложение.", 503)


def _tail(text: str, limit: int = OUTPUT_TAIL_CHARS) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[-limit:]


def _run_build(npm: str, cwd: Path) -> dict[str, Any]:
    started = time.perf_counter()
    run_kwargs: dict[str, Any] = {}
    if os.name == "nt":
        run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        completed = subprocess.run(
            [npm, "run", "build"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=BUILD_TIMEOUT_SECONDS,
            shell=(os.name == "nt"),
            **run_kwargs,
        )
        output = "\n".join(part for part in (completed.stdout, completed.stderr) if part)
        return {
            "ok": completed.returncode == 0,
            "returncode": completed.returncode,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "output_tail": _tail(output),
        }
    except subprocess.TimeoutExpired as exc:
        output = "\n".join(
            str(part.decode("utf-8", "replace") if isinstance(part, bytes) else part)
            for part in (exc.stdout, exc.stderr)
            if part
        )
        return {
            "ok": False,
            "returncode": None,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "output_tail": _tail(output or f"Сборка не завершилась за {BUILD_TIMEOUT_SECONDS} с."),
        }
    except OSError as exc:
        return {
            "ok": False,
            "returncode": None,
            "duration_ms": int((time.perf_counter() - started) * 1000),
            "output_tail": str(exc),
        }


def rebuild_frontends(base_dir: Path) -> dict[str, Any]:
    """Собирает основной фронтенд и редактор перевода."""
    if not _build_lock.acquire(blocking=False):
        raise AppError("Сборка уже выполняется, дождитесь её завершения.", 409)
    try:
        npm = _find_npm()
        targets: list[dict[str, Any]] = []
        for target_id, relative_path, label in BUILD_TARGETS:
            project_dir = base_dir / relative_path
            if not (project_dir / "package.json").is_file():
                targets.append(
                    {
                        "id": target_id,
                        "label": label,
                        "ok": False,
                        "returncode": None,
                        "duration_ms": 0,
                        "output_tail": f"Не найден проект: {project_dir}",
                    }
                )
                continue
            result = _run_build(npm, project_dir)
            targets.append({"id": target_id, "label": label, **result})
        return {
            "ok": all(item["ok"] for item in targets),
            "targets": targets,
        }
    finally:
        _build_lock.release()
