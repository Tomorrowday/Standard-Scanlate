@echo off
setlocal
cd /d "%~dp0"
set "PYTHONPATH=%CD%\src;%PYTHONPATH%"

set "UV_EXE="
where uv >nul 2>nul
if not errorlevel 1 set "UV_EXE=uv"

if not defined UV_EXE (
  if exist "tools\uv\uv.exe" set "UV_EXE=%CD%\tools\uv\uv.exe"
)

if not defined UV_EXE (
  echo [0/5] uv not found. Installing portable uv into tools\uv ...
  call "scripts\ensure_uv.bat"
  if errorlevel 1 (
    echo [Error] Could not download uv automatically.
    echo Check your internet connection or install uv manually: https://docs.astral.sh/uv/
    pause
    exit /b 1
  )
  if exist "tools\uv\uv.exe" set "UV_EXE=%CD%\tools\uv\uv.exe"
)

if not defined UV_EXE (
  echo [Error] uv is not available. Install it: https://docs.astral.sh/uv/
  pause
  exit /b 1
)

rem Add local uv to PATH so the updater can also run uv sync.
if exist "tools\uv\uv.exe" set "PATH=%CD%\tools\uv;%PATH%"

rem PyTorch needs the VC++ runtime; install it before the long dependency sync.
if exist "scripts\check_vc_redist.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\check_vc_redist.ps1"
  if errorlevel 1 goto :fail
)

echo [1/5] Syncing Python 3.11 environment...
if exist ".venv\Scripts\python.exe" (
  "%UV_EXE%" sync --locked --quiet
) else (
  "%UV_EXE%" sync --locked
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
