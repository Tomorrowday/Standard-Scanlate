"""Автоматические обновления Standard Scanlate.

Обычные пользователи работают с release-архивами (без git и без Node.js):
start.bat перед запуском вызывает ``python -m scanlate.updater auto``,
который проверяет последний GitHub Release, скачивает архив с уже собранным
интерфейсом, проверяет SHA-256, делает бэкап БД и аккуратно заменяет файлы.
Разработчики с git-клоном обновляются через fast-forward ``git pull``,
если рабочее дерево чистое.
"""
from __future__ import annotations

from .core import (
    DEFAULT_GITHUB_REPO,
    apply_pending_update,
    auto_update,
    check_for_update,
    download_and_stage_update,
    get_pending,
    is_git_checkout,
    read_last_update,
)

__all__ = [
    "DEFAULT_GITHUB_REPO",
    "apply_pending_update",
    "auto_update",
    "check_for_update",
    "download_and_stage_update",
    "get_pending",
    "is_git_checkout",
    "read_last_update",
]
