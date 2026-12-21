@echo off
setlocal
rem Downloads portable uv (Windows x64) into <project>\tools\uv without system install.
set "ROOT=%~dp0.."
for %%I in ("%ROOT%") do set "ROOT=%%~fI"
set "TARGET=%ROOT%\tools\uv"
set "UV_TARGET=%TARGET%"

if exist "%TARGET%\uv.exe" exit /b 0
if not exist "%TARGET%" mkdir "%TARGET%" >nul 2>nul
if not exist "%TARGET%" exit /b 1

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; try { [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12 } catch {}; $target=[IO.Path]::GetFullPath($env:UV_TARGET); New-Item -ItemType Directory -Force -Path $target | Out-Null; $zip=Join-Path $env:TEMP ('uv-' + [guid]::NewGuid().ToString('N') + '.zip'); try { Invoke-WebRequest -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $zip -UseBasicParsing; Expand-Archive -LiteralPath $zip -DestinationPath $target -Force } finally { Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue }"
if errorlevel 1 exit /b 1
if not exist "%TARGET%\uv.exe" exit /b 1
exit /b 0
