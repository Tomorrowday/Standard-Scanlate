"""Ченджлог и обнаружение смены версии приложения.

Модуль хранит в ``data/updates/version_state.json`` последнюю увиденную
версию, флаг непоказанного ченджлога и статус автоматической пересборки
фронтенда. Он не зависит от FastAPI и тяжёлых ML-модулей.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

CHANGELOG_FILENAME = "CHANGELOG.md"
FRONTEND_TARGETS = ("frontend/web", "frontend/translator_ui")

_state_lock = threading.RLock()


def _parse_version(version: str) -> tuple[int, ...]:
    cleaned = (version or "").strip().lstrip("vV")
    main = re.split(r"[-+]", cleaned, maxsplit=1)[0]
    parts: list[int] = []
    for chunk in main.split("."):
        match = re.match(r"\d+", chunk)
        parts.append(int(match.group()) if match else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def parse_changelog(text: str) -> list[dict[str, Any]]:
    """Разбирает Markdown-ченджлог в список версий (сверху самая новая).

    Ожидаемый формат секций: ``## 1.0.4 — 2026-12-24`` и маркированные
    списки ``- изменение``. Строки без маркера продолжают предыдущий пункт.
    """
    entries: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for raw_line in (text or "").splitlines():
        line = raw_line.rstrip()
        heading = re.match(r"^##\s+(?!#)(.+?)\s*$", line)
        if heading:
            title = heading.group(1).strip()
            version_match = re.search(r"v?(\d+(?:\.\d+)+(?:[-+][0-9A-Za-z.-]+)?)", title)
            if not version_match:
                current = None
                continue
            version = version_match.group(1)
            rest = title[version_match.end():].strip(" \t-—–:|[]")
            date_match = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", rest)
            date = None
            if date_match:
                date = date_match.group(1)
                rest = (rest[:date_match.start()] + rest[date_match.end():]).strip(" \t-—–:|[]")
            current = {
                "version": version,
                "title": rest or None,
                "date": date,
                "changes": [],
            }
            entries.append(current)
            continue
        if current is None:
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("### "):
            subheading = stripped[4:].strip()
            if subheading:
                current["changes"].append(subheading)
            continue
        bullet = re.match(r"^\s*[-*+]\s+(.*)$", line)
        if bullet:
            item = bullet.group(1).strip()
            if item:
                current["changes"].append(item)
            continue
        if current["changes"] and not stripped.startswith("#"):
            current["changes"][-1] = f"{current['changes'][-1]} {stripped}".strip()
    entries.sort(key=lambda item: _parse_version(str(item.get("version") or "")), reverse=True)
    return entries


def load_changelog(base_dir: Path | str) -> list[dict[str, Any]]:
    path = Path(base_dir) / CHANGELOG_FILENAME
    if not path.is_file():
        return []
    try:
        return parse_changelog(path.read_text(encoding="utf-8"))
    except OSError:
        return []


def version_state_path(data_dir: Path | str) -> Path:
    return Path(data_dir) / "updates" / "version_state.json"


def _read_state(data_dir: Path | str) -> dict[str, Any] | None:
    path = version_state_path(data_dir)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def _write_state(data_dir: Path | str, state: dict[str, Any]) -> None:
    path = version_state_path(data_dir)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        logger.warning("Не удалось сохранить состояние версии в %s", path, exc_info=True)


def _read_last_update(base_dir: Path) -> dict[str, Any] | None:
    path = Path(base_dir) / "data" / "updates" / "last_update.json"
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else None
    except (OSError, ValueError):
        return None


def register_startup(base_dir: Path | str, data_dir: Path | str, version: str) -> dict[str, Any]:
    """Фиксирует запуск версии и определяет, обновилось ли приложение.

    При первом запуске (файла состояния ещё нет) версия считается базовой,
    кроме случая, когда апдейтер оставил ``last_update.json`` для этой же
    версии — тогда обновление с прошлой версии всё равно будет показано.
    """
    normalized = (version or "").strip().lstrip("vV")
    now = int(time.time())
    with _state_lock:
        state = _read_state(data_dir)
        changed = False
        last_update = _read_last_update(base_dir)
        if state is None:
            state = {
                "current_version": normalized,
                "previous_version": None,
                "pending": False,
            }
            if last_update:
                applied_version = str(last_update.get("version") or "").strip().lstrip("vV")
                from_version = str(last_update.get("from_version") or "").strip().lstrip("vV")
                if applied_version == normalized and from_version and from_version != normalized:
                    state["previous_version"] = from_version
                    state["pending"] = True
                    state["detected_at"] = now
                    changed = True
        else:
            previous = str(state.get("current_version") or "").strip().lstrip("vV")
            if previous and previous != normalized:
                state["previous_version"] = previous
                state["current_version"] = normalized
                state["pending"] = True
                state["detected_at"] = now
                state["rebuild"] = None
                changed = True
            else:
                state["current_version"] = normalized
        state.setdefault("current_version", normalized)
        _write_state(data_dir, state)
        frontend_ready = False
        if last_update:
            applied_version = str(last_update.get("version") or "").strip().lstrip("vV")
            frontend_ready = applied_version == normalized and bool(last_update.get("frontend_ready"))
        return {
            "version_changed": changed,
            "previous_version": state.get("previous_version"),
            "current_version": normalized,
            "pending": bool(state.get("pending")),
            "needs_frontend_rebuild": changed and not frontend_ready,
            "state": state,
        }


def get_changelog_info(base_dir: Path | str, data_dir: Path | str, version: str) -> dict[str, Any]:
    normalized = (version or "").strip().lstrip("vV")
    state = _read_state(data_dir) or {}
    return {
        "current_version": normalized,
        "previous_version": state.get("previous_version"),
        "updated": bool(state.get("pending")),
        "entries": load_changelog(base_dir),
        "frontend_rebuild": state.get("rebuild"),
    }


def acknowledge_changelog(data_dir: Path | str) -> dict[str, Any]:
    """Помечает ченджлог показанным, чтобы окно не всплывало снова."""
    with _state_lock:
        state = _read_state(data_dir) or {}
        state["pending"] = False
        state["acknowledged_version"] = str(state.get("current_version") or "")
        state["acknowledged_at"] = int(time.time())
        _write_state(data_dir, state)
        return {"ok": True, "pending": False}


def _frontend_projects_exist(base_dir: Path) -> bool:
    return any((base_dir / relative / "package.json").is_file() for relative in FRONTEND_TARGETS)


def _find_npm() -> str | None:
    names = ("npm.cmd", "npm") if os.name == "nt" else ("npm",)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _run_frontend_rebuild(base_dir: Path) -> dict[str, Any]:
    from scanlate.tracker.frontend_build import rebuild_frontends

    return rebuild_frontends(base_dir)


def _set_rebuild_status(data_dir: Path | str, status: dict[str, Any]) -> None:
    with _state_lock:
        state = _read_state(data_dir) or {}
        state["rebuild"] = status
        _write_state(data_dir, state)


def _failure_message(result: dict[str, Any]) -> str:
    targets = result.get("targets") or []
    for target in targets:
        if isinstance(target, dict) and not target.get("ok"):
            tail = str(target.get("output_tail") or "").strip()
            label = str(target.get("label") or target.get("id") or "интерфейс")
            if tail:
                return f"{label}: {tail[-600:]}"
            return f"{label}: сборка завершилась с ошибкой"
    return "сборка завершилась с ошибкой"


def schedule_frontend_rebuild(
    base_dir: Path | str,
    data_dir: Path | str,
    version: str,
    *,
    synchronous: bool = False,
) -> dict[str, Any]:
    """Запускает пересборку фронтендов в фоне при обновлении версии.

    Ошибки сборки не должны ломать запуск приложения: они сохраняются в
    состояние и показываются в окне ченджлога.
    """
    base = Path(base_dir)
    normalized = (version or "").strip().lstrip("vV")
    if not _frontend_projects_exist(base):
        status = {
            "status": "skipped",
            "version": normalized,
            "message": "Исходники интерфейса не найдены — пересборка не требуется",
            "finished_at": int(time.time()),
        }
        _set_rebuild_status(data_dir, status)
        return status
    if _find_npm() is None:
        status = {
            "status": "skipped",
            "version": normalized,
            "message": "npm не найден — интерфейс не пересобран",
            "finished_at": int(time.time()),
        }
        _set_rebuild_status(data_dir, status)
        return status

    status = {
        "status": "running",
        "version": normalized,
        "message": "Пересобираем интерфейс в фоне…",
        "started_at": int(time.time()),
    }
    _set_rebuild_status(data_dir, status)

    def worker() -> None:
        started = time.time()
        try:
            result = _run_frontend_rebuild(base)
            if isinstance(result, dict) and result.get("ok"):
                update = {
                    "status": "ok",
                    "version": normalized,
                    "message": "Интерфейс пересобран",
                    "duration_ms": int((time.time() - started) * 1000),
                    "finished_at": int(time.time()),
                }
            else:
                update = {
                    "status": "failed",
                    "version": normalized,
                    "message": f"Не удалось пересобрать интерфейс: {_failure_message(result if isinstance(result, dict) else {})}",
                    "duration_ms": int((time.time() - started) * 1000),
                    "finished_at": int(time.time()),
                }
        except Exception as exc:  # noqa: BLE001
            logger.warning("Автоматическая пересборка интерфейса не удалась: %s", exc)
            update = {
                "status": "failed",
                "version": normalized,
                "message": f"Не удалось пересобрать интерфейс: {exc}",
                "duration_ms": int((time.time() - started) * 1000),
                "finished_at": int(time.time()),
            }
        _set_rebuild_status(data_dir, update)

    if synchronous:
        worker()
    else:
        thread = threading.Thread(target=worker, name="auto-frontend-rebuild", daemon=True)
        thread.start()
    return status


def maybe_handle_version_change(base_dir: Path | str, data_dir: Path | str, version: str) -> dict[str, Any]:
    """Вызывается на старте приложения: фиксирует версию и при смене запускает сборку."""
    startup = register_startup(base_dir, data_dir, version)
    if startup.get("version_changed"):
        if startup.get("needs_frontend_rebuild"):
            logger.info(
                "Версия обновлена: %s → %s. Запускаю пересборку интерфейса, если доступен npm.",
                startup.get("previous_version"),
                startup.get("current_version"),
            )
            schedule_frontend_rebuild(base_dir, data_dir, version)
        else:
            logger.info(
                "Версия обновлена: %s → %s. Интерфейс уже собран апдейтером.",
                startup.get("previous_version"),
                startup.get("current_version"),
            )
    return startup


__all__ = [
    "CHANGELOG_FILENAME",
    "acknowledge_changelog",
    "get_changelog_info",
    "load_changelog",
    "maybe_handle_version_change",
    "parse_changelog",
    "register_startup",
    "schedule_frontend_rebuild",
    "version_state_path",
]
