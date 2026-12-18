"""Апскейлер MangaJaNai: headless-бэкенд, профиль 2× PNG и менеджер задач."""
from __future__ import annotations

from scanlate.core.gpu import GPU_LOCK

from .backend import (
    check_version,
    discover_model_dirs,
    find_upscaler_executable,
    list_devices,
    probe_upscaler,
    probe_version,
)
from .config import (
    DEFAULT_EXE_PATH,
    DEFAULT_PROFILE,
    DEFAULT_PROFILE_FLAGS,
    UpscalerConflictError,
    UpscalerError,
    UpscalerNotFoundError,
)
from .manager import UpscaleJob, UpscalerState
from .runner import (
    build_command,
    expected_output_names,
    install_upscale_dir,
    list_images,
    retouch_is_complete,
    select_input,
)

__all__ = [
    "DEFAULT_EXE_PATH",
    "DEFAULT_PROFILE",
    "DEFAULT_PROFILE_FLAGS",
    "GPU_LOCK",
    "UpscaleJob",
    "UpscalerConflictError",
    "UpscalerError",
    "UpscalerNotFoundError",
    "UpscalerState",
    "build_command",
    "check_version",
    "discover_model_dirs",
    "expected_output_names",
    "find_upscaler_executable",
    "install_upscale_dir",
    "list_devices",
    "list_images",
    "probe_upscaler",
    "probe_version",
    "retouch_is_complete",
    "select_input",
]
