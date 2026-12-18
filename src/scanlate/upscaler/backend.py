"""Поиск и проверка headless-бэкенда MangaJaNai.

Бэкенд — отдельный исполняемый файл ``mangajanai_upscale.exe`` из
MangaJaNaiConverterGui. Здесь нет запуска апскейла: только автопоиск
исполняемого файла, проверка ``--version`` / ``--list-devices`` и поиск
каталогов с ONNX-моделями (CLI ищет их по ``-m``).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import (
    DEFAULT_EXE_PATH,
    DEFAULT_PROFILE,
    DEFAULT_PROFILE_FLAGS,
    EXE_RELATIVE_CANDIDATE,
    PROBE_TIMEOUT_SEC,
)

_VERSION_RE = re.compile(r"(\d+\.\d+(?:\.\d+){0,3})")


def executable_prefix(exe: str | Path) -> list[str]:
    """Команда для запуска бэкенда (поддерживает .exe, .py и .bat/.cmd)."""
    path = Path(exe)
    suffix = path.suffix.lower()
    if suffix == ".py":
        return [sys.executable, str(path)]
    if os.name == "nt" and suffix in (".bat", ".cmd"):
        return [os.environ.get("COMSPEC", "cmd.exe"), "/c", str(path)]
    return [str(path)]


def _run_capture(
    exe: str | Path,
    args: list[str],
    *,
    timeout: float = PROBE_TIMEOUT_SEC,
) -> subprocess.CompletedProcess[str]:
    command = [*executable_prefix(exe), *args]
    child_env = os.environ.copy()
    child_env["PYTHONIOENCODING"] = "utf-8"
    child_env["PYTHONUTF8"] = "1"
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
        "env": child_env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(command, **kwargs)


def find_upscaler_executable(config: Any = None) -> Path | None:
    """Находит ``mangajanai_upscale`` (exe) с учётом явных переопределений.

    Порядок:
      1. ``config.upscaler_exe`` (если задан — он авторитетен);
      2. переменная окружения ``MANGA_UPSCALER_EXE`` / ``MANGAIANAI_UPSCALE_EXE``
         (если задана — она авторитетна);
      3. ``<base_dir>/../MangaJaNaiConverterGui/inference/...``;
      4. ``<base_dir>/MangaJaNaiConverterGui/inference/...``;
      5. ``mangajanai_upscale`` в ``PATH``.
    """
    base_dir = Path(config.base_dir).expanduser() if config is not None and getattr(config, "base_dir", None) else None

    configured = getattr(config, "upscaler_exe", None) if config is not None else None
    if configured:
        candidate = Path(configured).expanduser()
        if not candidate.is_absolute() and base_dir is not None:
            candidate = base_dir / candidate
        candidate = candidate.resolve(strict=False)
        return candidate if candidate.is_file() else None

    env_value = (
        os.environ.get("MANGA_UPSCALER_EXE")
        or os.environ.get("MANGAIANAI_UPSCALE_EXE")
        or ""
    ).strip().strip('"')
    if env_value:
        candidate = Path(env_value).expanduser()
        if not candidate.is_absolute() and base_dir is not None:
            candidate = base_dir / candidate
        candidate = candidate.resolve(strict=False)
        return candidate if candidate.is_file() else None

    for candidate in (
        DEFAULT_EXE_PATH,
        (base_dir.parent / EXE_RELATIVE_CANDIDATE) if base_dir is not None else None,
        (base_dir / EXE_RELATIVE_CANDIDATE) if base_dir is not None else None,
    ):
        if candidate is None:
            continue
        try:
            resolved = candidate.expanduser().resolve(strict=False)
        except OSError:
            resolved = candidate
        if resolved.is_file():
            return resolved

    which = shutil.which("mangajanai_upscale") or shutil.which("mangajanai_upscale.exe")
    if which:
        return Path(which).resolve(strict=False)
    return None


def discover_model_dirs(exe: str | Path | None, config: Any = None) -> list[Path]:
    """Каталоги с ONNX-моделями для флага ``-m``.

    Сначала явная переменная ``MANGA_UPSCALER_MODELS_DIR`` (через ``;`` /
    ``os.pathsep``), затем ``aji-runtime.json`` рядом с exe (там GUI хранит
    пути к pack-каталогам моделей), затем общий pack store в
    ``%LOCALAPPDATA%/the-database/aji/packs`` и папка ``models`` рядом с exe.
    """
    dirs: list[Path] = []
    seen: set[str] = set()

    def add(value: str | Path) -> None:
        try:
            path = Path(value).expanduser().resolve(strict=False)
        except OSError:
            return
        if not path.is_dir():
            return
        key = os.path.normcase(str(path))
        if key in seen:
            return
        seen.add(key)
        dirs.append(path)

    env_dirs = (
        os.environ.get("MANGA_UPSCALER_MODELS_DIR")
        or os.environ.get("MANGAIANAI_MODELS_DIR")
        or ""
    ).strip()
    if env_dirs:
        for part in env_dirs.split(os.pathsep):
            part = part.strip().strip('"')
            if part:
                add(part)
        return dirs

    exe_path: Path | None = None
    if exe:
        exe_path = Path(exe).expanduser()
        try:
            exe_path = exe_path.resolve(strict=False)
        except OSError:
            pass

    runtime_models: list[str] = []
    if exe_path is not None:
        runtime_json = exe_path.parent / "aji-runtime.json"
        if runtime_json.is_file():
            try:
                payload = json.loads(runtime_json.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                payload = None
            if isinstance(payload, dict):
                models = payload.get("models")
                if isinstance(models, list):
                    runtime_models = [str(item) for item in models if isinstance(item, (str, Path))]
            for item in runtime_models:
                add(item)

    if not runtime_models:
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        if local_app_data:
            packs = Path(local_app_data) / "the-database" / "aji" / "packs"
            if packs.is_dir():
                try:
                    candidates = sorted(
                        (p for p in packs.glob("models-*/*") if p.is_dir()),
                        key=lambda p: p.name.casefold(),
                    )
                except OSError:
                    candidates = []
                for candidate in candidates:
                    try:
                        has_onnx = any(candidate.glob("*.onnx"))
                    except OSError:
                        has_onnx = False
                    if has_onnx:
                        add(candidate)

    if exe_path is not None:
        add(exe_path.parent / "models")
    if config is not None:
        base_dir = getattr(config, "base_dir", None)
        if base_dir:
            models_env = (os.environ.get("MANGA_MODELS_DIR") or "").strip()
            models_base = Path(models_env).expanduser() if models_env else (Path(base_dir) / "models")
            if not models_base.is_absolute():
                models_base = (Path(base_dir) / models_base).resolve()
            add(models_base / "upscaler")
    return dirs


def probe_version(exe: str | Path) -> dict[str, Any]:
    """Проверка ``--version``. Возвращает ok/version/raw/error."""
    try:
        completed = _run_capture(exe, ["--version"])
    except FileNotFoundError:
        return {"ok": False, "version": None, "raw": "", "error": "Исполняемый файл не найден"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "version": None, "raw": "", "error": "Проверка --version превысила таймаут"}
    except OSError as exc:
        return {"ok": False, "version": None, "raw": "", "error": f"Не удалось запустить бэкенд: {exc}"}

    stdout = (completed.stdout or "").strip()
    stderr = (completed.stderr or "").strip()
    raw = "\n".join(part for part in (stdout, stderr) if part).strip()
    if completed.returncode != 0:
        return {
            "ok": False,
            "version": None,
            "raw": raw,
            "error": raw.splitlines()[-1] if raw else f"--version завершился с кодом {completed.returncode}",
        }
    match = _VERSION_RE.search(raw)
    version = match.group(1) if match else (raw.splitlines()[0].strip() if raw else None)
    if not version:
        return {"ok": False, "version": None, "raw": raw, "error": "Бэкенд не вывел версию"}
    return {"ok": True, "version": version, "raw": raw, "error": None}


def check_version(exe: str | Path) -> str | None:
    """Простая обёртка: версия строкой или None."""
    result = probe_version(exe)
    return result.get("version") if result.get("ok") else None


def list_devices(exe: str | Path) -> list[dict[str, Any]]:
    """Проверка ``--list-devices``. Возвращает список GPU (или пустой список)."""
    try:
        completed = _run_capture(exe, ["--list-devices"])
    except (OSError, subprocess.TimeoutExpired):
        return []
    if completed.returncode != 0:
        return []
    text = (completed.stdout or "").strip() or (completed.stderr or "").strip()
    if not text:
        return []
    payload: Any = None
    try:
        payload = json.loads(text)
    except ValueError:
        start = text.find("[")
        end = text.rfind("]")
        if start != -1 and end > start:
            try:
                payload = json.loads(text[start : end + 1])
            except ValueError:
                payload = None
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        return []
    devices: list[dict[str, Any]] = []
    for item in payload:
        if isinstance(item, dict):
            devices.append(item)
    return devices


def probe_devices(exe: str | Path) -> dict[str, Any]:
    """Результат ``--list-devices`` с диагностикой ошибки."""
    try:
        completed = _run_capture(exe, ["--list-devices"])
    except FileNotFoundError:
        return {"ok": False, "devices": [], "error": "Исполняемый файл не найден"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "devices": [], "error": "Проверка --list-devices превысила таймаут"}
    except OSError as exc:
        return {"ok": False, "devices": [], "error": f"Не удалось запустить бэкенд: {exc}"}
    if completed.returncode != 0:
        detail = ((completed.stdout or "") + "\n" + (completed.stderr or "")).strip()
        return {
            "ok": False,
            "devices": [],
            "error": detail.splitlines()[-1] if detail else f"--list-devices завершился с кодом {completed.returncode}",
        }
    devices = list_devices(exe)
    return {"ok": True, "devices": devices, "error": None}


def probe_upscaler(config: Any = None, *, exe: str | Path | None = None) -> dict[str, Any]:
    """Полная сводка о бэкенде для UI/health-check."""
    path = Path(exe).expanduser() if exe else find_upscaler_executable(config)
    if path is not None:
        try:
            path = path.resolve(strict=False)
        except OSError:
            pass

    base: dict[str, Any] = {
        "available": False,
        "exe": str(path) if path is not None else None,
        "path": str(path) if path is not None else None,
        "version": None,
        "version_ok": False,
        "devices": [],
        "devices_ok": False,
        "device": None,
        "model_dirs": [],
        "profile": DEFAULT_PROFILE,
        "profile_args": list(DEFAULT_PROFILE_FLAGS),
        "error": None,
        "warning": None,
    }
    if path is None:
        base["error"] = (
            "Не найден mangajanai_upscale.exe. Установите MangaJaNai Converter GUI "
            "или задайте MANGA_UPSCALER_EXE в .env."
        )
        return base
    if not path.is_file():
        base["error"] = f"Исполняемый файл не найден: {path}"
        return base

    version_info = probe_version(path)
    base["version_ok"] = bool(version_info["ok"])
    base["version"] = version_info.get("version")
    if not version_info["ok"]:
        base["error"] = version_info.get("error") or "Бэкенд не прошёл проверку --version"
        return base

    devices_info = probe_devices(path)
    base["devices_ok"] = bool(devices_info["ok"])
    base["devices"] = devices_info.get("devices") or []
    if base["devices"]:
        first = base["devices"][0]
        base["device"] = first.get("name") if isinstance(first, dict) else str(first)
    elif not devices_info["ok"]:
        base["warning"] = devices_info.get("error")
    else:
        base["warning"] = "Бэкенд не сообщил ни об одном GPU-устройстве"

    base["model_dirs"] = [str(p) for p in discover_model_dirs(path, config)]
    base["available"] = True
    return base


__all__ = [
    "check_version",
    "discover_model_dirs",
    "executable_prefix",
    "find_upscaler_executable",
    "list_devices",
    "probe_devices",
    "probe_upscaler",
    "probe_version",
]
