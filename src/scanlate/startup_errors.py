"""Понятные русскоязычные сообщения об ошибках запуска приложения.

Модуль намеренно не импортирует тяжёлые зависимости (torch, fastapi и т.п.),
чтобы его можно было использовать, даже если окружение повреждено.
"""
from __future__ import annotations

import sys

EXIT_STARTUP_ERROR = 42

_VC_REDIST_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"


def format_startup_error(exc: BaseException | None = None, *, detail: str = "") -> str:
    """Возвращает русский текст: причина ошибки запуска и что сделать."""
    if exc is not None:
        text = f"{type(exc).__name__}: {exc}"
    else:
        text = detail or ""
    lower = text.lower()
    lines: list[str] = ["", "=" * 60]

    torch_dll_error = (
        ("winerror 1114" in lower or "winerror 126" in lower)
        and ("c10.dll" in lower or "torch" in lower)
    )
    if torch_dll_error:
        lines.extend(
            [
                "ОШИБКА ЗАПУСКА: НЕ УДАЛОСЬ ЗАГРУЗИТЬ PYTORCH",
                "=" * 60,
                "Причина: не загружается библиотека PyTorch (c10.dll) или её зависимость.",
                "Обычно это старая версия Microsoft Visual C++ Redistributable 2015-2022 (x64):",
                "PyTorch 2.9 требует msvcp140.dll версии 14.40 или новее.",
                "",
                "Что сделать:",
                "  1. Скачайте и установите актуальный Microsoft Visual C++ Redistributable 2015-2022 (x64):",
                f"     {_VC_REDIST_URL}",
                "  2. Подтвердите запрос прав администратора (UAC).",
                "  3. Перезагрузите Windows и снова запустите start.bat.",
                "  4. Если установщик пишет, что другая версия уже установлена, удалите старые",
                "     пакеты Microsoft Visual C++ 2015-2022 Redistributable (x64) в",
                "     \"Параметры -> Приложения -> Установленные приложения\", перезагрузите ПК",
                "     и установите пакет по ссылке выше.",
            ]
        )
    elif isinstance(exc, ModuleNotFoundError) or "no module named" in lower:
        lines.extend(
            [
                "ОШИБКА ЗАПУСКА: НЕ ХВАТАЕТ PYTHON-ЗАВИСИМОСТЕЙ",
                "=" * 60,
                "Причина: не установлен или повреждён один из Python-пакетов.",
                "",
                "Что сделать:",
                "  1. Закройте окно и снова запустите start.bat - он установит зависимости.",
                "  2. Проверьте интернет и отключите VPN/прокси, если они мешают загрузке.",
                "  3. Если не помогает, удалите папку .venv и снова запустите start.bat.",
            ]
        )
    elif "address already in use" in lower or "10048" in lower or "bind on address" in lower:
        lines.extend(
            [
                "ОШИБКА ЗАПУСКА: ПОРТ 8765 УЖЕ ЗАНЯТ",
                "=" * 60,
                "Причина: на компьютере уже запущен другой экземпляр Standard Scanlate",
                "или другая программа использует порт 8765.",
                "",
                "Что сделать:",
                "  1. Закройте все другие окна Standard Scanlate.",
                "  2. Перезапустите start.bat.",
                "  3. Если порт всё ещё занят, перезагрузите компьютер.",
            ]
        )
    else:
        lines.extend(
            [
                "ОШИБКА ЗАПУСКА STANDARD SCANLATE",
                "=" * 60,
                "Причина: при запуске приложения возникла ошибка.",
                "Подробности — в сообщениях выше и в папке logs.",
                "",
                "Что сделать:",
                "  1. Закройте другие окна Standard Scanlate (порт 8765 мог быть занят).",
                "  2. Если выше есть WinError 1114/126 или c10.dll, установите/обновите",
                "     Microsoft Visual C++ Redistributable 2015-2022 (x64):",
                f"     {_VC_REDIST_URL}",
                "     и перезагрузите Windows.",
                "  3. Если выше ошибка про отсутствующие модули или пакеты, удалите папку",
                "     .venv и снова запустите start.bat.",
                "  4. Перезапустите start.bat. Если ошибка повторяется, приложите текст ошибки",
                "     выше к issue на GitHub.",
            ]
        )

    lines.append("=" * 60)
    return "\n".join(lines)


def print_startup_error(exc: BaseException | None = None, *, detail: str = "") -> None:
    print(format_startup_error(exc, detail=detail), file=sys.stderr)
