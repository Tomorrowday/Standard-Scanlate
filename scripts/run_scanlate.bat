@echo off
cd /d "%~dp0.."

if exist "frontend\web\dist\index.html" if exist "frontend\translator_ui\out\index.html" goto :frontend_ready

where npm >nul 2>nul
if errorlevel 1 goto :fail_frontend

echo [3/5] Building frontend for the first launch...
if exist "frontend\web\dist\index.html" goto :build_translator
pushd frontend\web
if not exist "node_modules" (
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    popd
    goto :fail_frontend
  )
)
call npm run build
if errorlevel 1 (
  popd
  goto :fail_frontend
)
popd

:build_translator
if exist "frontend\translator_ui\out\index.html" goto :frontend_ready
pushd frontend\translator_ui
if not exist "node_modules" (
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    popd
    goto :fail_frontend
  )
)
call npm run build
if errorlevel 1 (
  popd
  goto :fail_frontend
)
popd

:frontend_ready
if exist "scripts\check_vc_redist.ps1" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\check_vc_redist.ps1"
  if errorlevel 1 goto :fail_vc
)

if not exist ".venv\.playwright-chromium-ok" (
  echo [4/5] Installing Chromium for Playwright...
  ".venv\Scripts\python.exe" -m playwright install chromium
  if errorlevel 1 goto :fail_playwright
  echo ok> ".venv\.playwright-chromium-ok"
) else (
  echo [4/5] Chromium for Playwright already installed.
)

echo [5/5] Starting Standard Scanlate at http://127.0.0.1:8765
echo Close this window or press Ctrl+C to stop.
echo All sections, including the translator editor, open from one address.
".venv\Scripts\python.exe" -m scanlate %*
set "APP_EXIT=%errorlevel%"
if "%APP_EXIT%"=="0" exit /b 0
if "%APP_EXIT%"=="42" goto :fail_app_reported
goto :fail_app

:fail_frontend
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\startup_help.ps1" -Kind frontend
pause
exit /b 0

:fail_vc
rem check_vc_redist.ps1 has already printed the Russian cause and instructions.
pause
exit /b 0

:fail_playwright
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\startup_help.ps1" -Kind playwright
pause
exit /b 0

:fail_app_reported
rem The Python entry point has already printed the Russian cause and instructions.
pause
exit /b 0

:fail_app
powershell -NoProfile -ExecutionPolicy Bypass -File "scripts\startup_help.ps1" -Kind app -ExitCode %APP_EXIT%
pause
exit /b 0
