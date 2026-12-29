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
  if errorlevel 1 goto :fail_uv
  if exist "tools\uv\uv.exe" set "UV_EXE=%CD%\tools\uv\uv.exe"
)

if not defined UV_EXE goto :fail_uv

rem Add local uv to PATH so the updater can also run uv sync.
if exist "tools\uv\uv.exe" set "PATH=%CD%\tools\uv;%PATH%"

echo [1/5] Syncing Python 3.11 environment...
set "NEED_SYNC=1"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -c "import hashlib,pathlib,sys; p=pathlib.Path('uv.lock'); m=pathlib.Path('.venv/.uv-lock-hash'); sys.exit(0 if (p.is_file() and m.is_file() and m.read_text().strip()==hashlib.sha256(p.read_bytes()).hexdigest()) else 1)" >nul 2>nul
  if not errorlevel 1 set "NEED_SYNC=0"
)
if "%NEED_SYNC%"=="1" (
  "%UV_EXE%" sync --locked --quiet
  if errorlevel 1 goto :fail_deps
  ".venv\Scripts\python.exe" -c "import hashlib,pathlib; pathlib.Path('.venv/.uv-lock-hash').write_text(hashlib.sha256(pathlib.Path('uv.lock').read_bytes()).hexdigest())" >nul 2>nul
)
if not exist ".venv\Scripts\python.exe" goto :fail_deps

if exist ".venv\Scripts\python.exe" (
  echo [2/5] Checking for updates...
  ".venv\Scripts\python.exe" -m scanlate.updater auto
  if errorlevel 1 echo [update] Update check failed, continuing with current version.
)

call "scripts\run_scanlate.bat" %*
exit /b %errorlevel%

:fail_uv
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\startup_help.ps1" -Kind uv
pause
exit /b 1

:fail_deps
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\startup_help.ps1" -Kind python_deps
pause
exit /b 1
