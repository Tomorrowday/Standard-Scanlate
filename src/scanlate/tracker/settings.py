from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .config import Config
from .models import AppSetting

DEFAULTS = {
    "library_root": "library",
    # legacy-ключ: оставлен для совместимости старых клиентов/тестов,
    # артефакты этапов теперь всегда строятся от library_root.
    "raw_dir": "data/raw",
    "browser_profile_dir": "data/browser-profile",
    "check_interval_minutes": 60,
    "scan_mode": "interval",
    "release_poll_interval_minutes": 30,
    "browser_headless": True,
    # «Сначала в корзину»: удаляемые этапы и мусор перемещаются в <library>/.trash.
    "delete_to_trash": False,
}

SCAN_MODES = ("on_start", "daily", "weekly", "interval")


def _defaults(config: Config) -> dict[str, Any]:
    return {
        "library_root": str(config.library_root),
        "raw_dir": str(config.data_dir / "raw"),
        "browser_profile_dir": str(config.data_dir / "browser-profile"),
        "check_interval_minutes": 60,
        "scan_mode": "interval",
        "release_poll_interval_minutes": 30,
        "browser_headless": True,
        "delete_to_trash": False,
    }


def _decode(key: str, value: str) -> Any:
    if key in ("browser_headless", "delete_to_trash"):
        return value.strip().lower() in ("1", "true", "yes", "on")
    if key in ("check_interval_minutes", "release_poll_interval_minutes"):
        try:
            return int(value)
        except ValueError:
            return DEFAULTS[key]
    if key == "scan_mode":
        return value if value in SCAN_MODES else DEFAULTS[key]
    return value


def get_settings(session: Session, config: Config) -> dict[str, Any]:
    values = _defaults(config)
    for row in session.query(AppSetting).all():
        if row.key in values:
            values[row.key] = _decode(row.key, row.value)
    try:
        from scanlate.library.core import resolve_library_root

        values["library_root"] = str(resolve_library_root(session, config))
    except Exception:
        pass
    return values


def update_settings(session: Session, config: Config, patch: dict[str, Any]) -> dict[str, Any]:
    for key, value in patch.items():
        if key not in DEFAULTS or value is None:
            continue
        if key == "check_interval_minutes":
            value = max(10, min(1440, int(value)))
        if key == "release_poll_interval_minutes":
            value = max(5, min(240, int(value)))
        if key == "scan_mode":
            if value not in SCAN_MODES:
                continue
        if key in ("browser_headless", "delete_to_trash"):
            value = bool(value)
        if key in ("library_root", "raw_dir", "browser_profile_dir"):
            text = str(value).strip()
            if not text:
                continue
            if key == "library_root":
                from pathlib import Path

                path = Path(text).expanduser()
                if not path.is_absolute():
                    path = Path(config.base_dir) / path
                text = str(path.resolve(strict=False))
            value = text
        row = session.get(AppSetting, key)
        encoded = ("true" if value else "false") if isinstance(value, bool) else str(value)
        if row is None:
            session.add(AppSetting(key=key, value=encoded))
        else:
            row.value = encoded
    session.flush()
    return get_settings(session, config)
