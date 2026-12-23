from __future__ import annotations

import pytest

from scanlate.startup_errors import EXIT_STARTUP_ERROR, format_startup_error

pytestmark = pytest.mark.unit


def test_torch_dll_error_message_explains_vc_runtime_and_next_steps():
    exc = OSError(
        '[WinError 1114] Произошел сбой в программе инициализации библиотеки '
        'динамической компоновки (DLL). Error loading "torch\\lib\\c10.dll" or one of its dependencies.'
    )

    message = format_startup_error(exc)

    assert "НЕ УДАЛОСЬ ЗАГРУЗИТЬ PYTORCH" in message
    assert "Visual C++ Redistributable" in message
    assert "https://aka.ms/vs/17/release/vc_redist.x64.exe" in message
    assert "start.bat" in message
    assert "Что сделать" in message


def test_missing_module_message_suggests_rerun_or_clean_venv():
    message = format_startup_error(ModuleNotFoundError("No module named 'torch'"))

    assert "НЕ ХВАТАЕТ PYTHON-ЗАВИСИМОСТЕЙ" in message
    assert "start.bat" in message
    assert ".venv" in message


def test_port_conflict_message_suggests_closing_other_copies():
    message = format_startup_error(RuntimeError("error while attempting to bind on address 127.0.0.1:8765: [WinError 10048]"))

    assert "ПОРТ 8765 УЖЕ ЗАНЯТ" in message
    assert "другие окна Standard Scanlate" in message


def test_generic_startup_message_is_russian_and_has_actions():
    message = format_startup_error(RuntimeError("boom"))

    assert "ОШИБКА ЗАПУСКА STANDARD SCANLATE" in message
    assert "Что сделать" in message
    assert "WinError 1114" in message


def test_startup_error_exit_code_is_distinct():
    assert EXIT_STARTUP_ERROR == 42
