"""Системная диагностика, менеджер моделей и обновления (API /api/system/*)."""
from __future__ import annotations

import ctypes
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from scanlate import __version__
from scanlate.changelog import acknowledge_changelog, get_changelog_info
from scanlate.core.device import system_info as device_system_info
from scanlate.models_catalog import (
    SPECS_BY_ID,
    custom_ocr_folders,
    delete_model,
    download_model,
    list_models,
    models_root,
)
from scanlate.updater.core import (
    check_for_update,
    download_and_stage_update,
    read_last_update,
)

router = APIRouter(prefix="/api/system", tags=["system"])


def _windows_memory() -> dict[str, Any] | None:
    if os.name != "nt":
        return None
    try:
        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = MEMORYSTATUSEX()
        status.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return None
        return {
            "total_mb": round(status.ullTotalPhys / (1024 * 1024), 1),
            "available_mb": round(status.ullAvailPhys / (1024 * 1024), 1),
        }
    except Exception:
        return None


def _disk_info(path: Path) -> dict[str, Any] | None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(str(path))
        return {
            "path": str(path),
            "total_bytes": usage.total,
            "used_bytes": usage.used,
            "free_bytes": usage.free,
        }
    except Exception:
        return None


def _config(request: Request):
    return request.app.state.config


@router.get("/info")
def system_info(request: Request):
    config = _config(request)
    base = Path(config.base_dir)
    model_root = models_root(base)
    data_dir = Path(config.data_dir)
    try:
        from scanlate.library import resolve_library_root

        with request.app.state.db.session() as session:
            library_root = resolve_library_root(session, config)
    except Exception:
        library_root = Path(config.library_root)
    cpu_name = platform.processor() or platform.machine()
    try:
        cpu_name = cpu_name.strip()
    except Exception:
        pass
    return {
        "app_version": __version__,
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "platform": platform.platform(),
        "os_name": os.name,
        "cpu_count": os.cpu_count(),
        "cpu_name": cpu_name,
        "memory": _windows_memory(),
        "base_dir": str(base),
        "data_dir": str(data_dir),
        "library_root": str(library_root),
        "models_dir": str(model_root),
        "disk": {
            "project": _disk_info(base),
            "models": _disk_info(model_root),
            "library": _disk_info(library_root),
        },
        "device": device_system_info(),
    }


@router.get("/models")
def system_models(request: Request):
    config = _config(request)
    base = Path(config.base_dir)
    items = list_models(base)
    missing = [item["id"] for item in items if item["required"] and not item["installed"]]
    return {
        "models_dir": str(models_root(base)),
        "models": items,
        "required_missing": missing,
        "custom_ocr_folders": custom_ocr_folders(base),
        "custom_ocr_hint": (
            "Свои OCR-модели можно положить вручную в models/ocr/<имя>/ "
            "(config.json + веса + tokenizer/processor и *.py, если нужен trust_remote_code)."
        ),
    }


def _spec_or_404(model_id: str):
    spec = SPECS_BY_ID.get(model_id)
    if spec is None:
        raise HTTPException(status_code=404, detail=f"Модель '{model_id}' не найдена в каталоге")
    return spec


@router.post("/models/{model_id}/download")
def system_download_model(model_id: str, request: Request):
    _spec_or_404(model_id)
    config = _config(request)
    try:
        result = download_model(model_id, config.base_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Не удалось скачать модель: {exc}") from exc
    return {"ok": result.get("installed", False), "model": result}


@router.delete("/models/{model_id}")
def system_delete_model(model_id: str, request: Request):
    _spec_or_404(model_id)
    config = _config(request)
    try:
        result = delete_model(model_id, config.base_dir)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось удалить модель: {exc}") from exc
    return {"ok": True, **result}


@router.post("/models/{model_id}/delete")
def system_delete_model_post(model_id: str, request: Request):
    return system_delete_model(model_id, request)


@router.post("/models/{model_id}/open-folder")
def system_open_model_folder(model_id: str, request: Request):
    _spec_or_404(model_id)
    config = _config(request)
    base = Path(config.base_dir)
    root = models_root(base)
    item = next((m for m in list_models(base) if m["id"] == model_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail="Модель не найдена")
    target = Path(item["path"])
    # Для файловых моделей открываем родительскую папку, для папок — саму папку.
    if item.get("download_mode") in ("file", "hf_cache"):
        folder = target.parent
    else:
        folder = target
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось создать папку: {exc}") from exc
    try:
        folder.resolve().relative_to(root.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Папка модели вне каталога models") from exc
    try:
        if os.name == "nt":
            os.startfile(str(folder))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Не удалось открыть папку: {exc}") from exc
    return {"ok": True, "path": str(folder)}


@router.get("/changelog")
def system_changelog(request: Request):
    config = _config(request)
    return get_changelog_info(Path(config.base_dir), Path(config.data_dir), __version__)


@router.post("/changelog/ack")
def system_changelog_ack(request: Request):
    config = _config(request)
    return acknowledge_changelog(Path(config.data_dir))


@router.get("/update")
def system_update_status(request: Request, force: bool = Query(False)):
    config = _config(request)
    info = check_for_update(Path(config.base_dir), force=force)
    info["last_update"] = read_last_update(Path(config.base_dir))
    return info


@router.post("/update/download")
def system_update_download(request: Request):
    config = _config(request)
    base = Path(config.base_dir)
    try:
        pending = download_and_stage_update(base)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "ok": True,
        "pending": pending,
        "message": (
            "Обновление скачано и проверено. Закройте окно приложения и снова запустите start.bat — "
            "новая версия установится автоматически перед запуском."
        ),
    }
