@echo off
cd /d "%~dp0.."

if exist "frontend\web\dist\index.html" if exist "frontend\translator_ui\out\index.html" goto :frontend_ready

where npm >nul 2>nul
if errorlevel 1 (
  echo [Error] Node.js 20+ with npm is required for the first frontend build.
  echo Use the release archive with prebuilt interface, or install Node.js.
  exit /b 1
)

echo [3/5] Building frontend for the first launch...
if exist "frontend\web\dist\index.html" goto :build_translator
pushd frontend\web
if not exist "node_modules" (
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    popd
    exit /b 1
  )
)
call npm run build
if errorlevel 1 (
  popd
  exit /b 1
)
popd

:build_translator
if exist "frontend\translator_ui\out\index.html" goto :frontend_ready
pushd frontend\translator_ui
if not exist "node_modules" (
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    popd
    exit /b 1
  )
)
call npm run build
if errorlevel 1 (
  popd
  exit /b 1
)
popd

:frontend_ready
if exist "scripts\check_vc_redist.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\check_vc_redist.ps1"
  if errorlevel 1 exit /b 1
)

echo [4/5] Checking Chromium for Playwright...
".venv\Scripts\python.exe" -m playwright install chromium
if errorlevel 1 exit /b 1

echo [5/5] Starting Standard Scanlate at http://127.0.0.1:8765
echo Close this window or press Ctrl+C to stop.
echo All sections, including the translator editor, open from one address.
".venv\Scripts\python.exe" -m scanlate %*
exit /b %errorlevel%
