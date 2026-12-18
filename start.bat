@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"

where uv >nul 2>nul
if errorlevel 1 (
  echo [Error] uv not found. Install it: https://docs.astral.sh/uv/
  pause
  exit /b 1
)

echo [1/5] Syncing Python 3.11 environment...
if exist ".venv\Scripts\python.exe" (
  uv sync --locked --quiet
) else (
  uv sync --locked
)
if errorlevel 1 goto :fail

if exist ".venv\Scripts\python.exe" (
  echo [2/5] Checking for updates...
  ".venv\Scripts\python.exe" -m scanlate.updater auto
  if errorlevel 1 echo [update] Update check failed, continuing with current version.
)

call "scripts\run_scanlate.bat" %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo Failed to start Standard Scanlate. See details above.
pause
exit /b 1
