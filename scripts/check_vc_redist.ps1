# Ensures Microsoft Visual C++ 2015-2022 Redistributable (x64) is installed and recent enough.
# PyTorch 2.9.x is built with MSVC 14.42 and uses constexpr std::mutex, so an older
# msvcp140.dll (before 14.40) makes `import torch` fail with WinError 1114 on c10.dll.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$RedistUrl = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$RequiredDlls = @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll')
$MinVersionMajor = 14
$MinVersionMinor = 40
$msvcpPath = Join-Path (Join-Path $env:SystemRoot 'System32') 'msvcp140.dll'
$msvcpVersion = ''

function Test-VCRuntime {
    $systemDir = Join-Path $env:SystemRoot 'System32'
    foreach ($dll in $RequiredDlls) {
        $path = Join-Path $systemDir $dll
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            return $false
        }
        try {
            $info = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($path)
        } catch {
            return $false
        }
        $isNewEnough = (
            $info.FileMajorPart -gt $MinVersionMajor -or
            ($info.FileMajorPart -eq $MinVersionMajor -and $info.FileMinorPart -ge $MinVersionMinor)
        )
        if (-not $isNewEnough) {
            return $false
        }
    }
    return $true
}

function Show-VCRuntimeError {
    param(
        [int]$ExitCode,
        [string]$TechnicalDetail
    )
    Write-Host ''
    Write-Host '============================================================'
    Write-Host 'ОШИБКА: НЕ УДАЛОСЬ ОБНОВИТЬ VISUAL C++ REDISTRIBUTABLE'
    Write-Host '============================================================'
    if ($msvcpVersion) {
        Write-Host ("Причина: в системе установлен устаревший msvcp140.dll ({0})." -f $msvcpVersion)
    } else {
        Write-Host 'Причина: в системе отсутствует msvcp140.dll.'
    }
    Write-Host ("PyTorch 2.9 требует Microsoft Visual C++ Redistributable 2015-2022 (x64) с msvcp140.dll версии {0}.{1}+." -f $MinVersionMajor, $MinVersionMinor)
    if ($TechnicalDetail) {
        Write-Host ("Техническая подробность: " + $TechnicalDetail)
    }
    if ($ExitCode -eq 1638) {
        Write-Host ''
        Write-Host 'Установщик вернул код 1638: Windows считает, что другая версия'
        Write-Host 'Visual C++ Redistributable уже установлена (конфликт версий или'
        Write-Host 'повреждённая запись установщика), поэтому автоматическое обновление не прошло.'
    } elseif ($ExitCode -eq 1618) {
        Write-Host ''
        Write-Host 'Установщик вернул код 1618: прямо сейчас уже выполняется другая установка.'
        Write-Host 'Закройте другие установщики, дождитесь их завершения и повторите запуск.'
    } elseif ($ExitCode -eq 1603) {
        Write-Host ''
        Write-Host 'Установщик вернул код 1603: установка была прервана (часто из-за антивируса,'
        Write-Host 'нехватки прав администратора или повреждённых старых компонентов Visual C++).'
    } elseif ($ExitCode -ne 0) {
        Write-Host ("Установщик завершился с кодом {0}." -f $ExitCode)
    }
    Write-Host ''
    Write-Host 'Что сделать:'
    Write-Host '  1. Откройте "Параметры -> Приложения -> Установленные приложения"'
    Write-Host '     (или "Панель управления -> Программы и компоненты").'
    Write-Host '  2. Удалите старые пакеты "Microsoft Visual C++ 2015-2022 Redistributable (x64)"'
    Write-Host '     и "Microsoft Visual C++ 2015 Redistributable (x64)", если они есть.'
    Write-Host '  3. Перезагрузите компьютер.'
    Write-Host '  4. Скачайте и установите актуальный пакет вручную:'
    Write-Host '     https://aka.ms/vs/17/release/vc_redist.x64.exe'
    Write-Host '     (при запросе UAC подтвердите установку от имени администратора).'
    Write-Host '  5. Перезагрузите Windows и снова запустите start.bat.'
    Write-Host ''
    Write-Host 'Если установщик снова выдаёт ошибку, проверьте интернет, временно отключите'
    Write-Host 'антивирус или добавьте папку программы в его исключения.'
    Write-Host '============================================================'
}

if (-not [Environment]::Is64BitOperatingSystem) {
    Write-Host ''
    Write-Host '============================================================'
    Write-Host 'ОШИБКА: ТРЕБУЕТСЯ 64-БИТНАЯ WINDOWS'
    Write-Host '============================================================'
    Write-Host 'Standard Scanlate и PyTorch работают только в 64-битной Windows (x64).'
    Write-Host 'Установите 64-битную версию Windows и снова запустите start.bat.'
    Write-Host '============================================================'
    exit 1
}

if (Test-VCRuntime) {
    exit 0
}

if (Test-Path -LiteralPath $msvcpPath -PathType Leaf) {
    try {
        $msvcpInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($msvcpPath)
        $msvcpVersion = $msvcpInfo.FileVersion
        Write-Host ("[Проверка] msvcp140.dll устарел ({0}); требуется версия {1}.{2}+." -f $msvcpVersion, $MinVersionMajor, $MinVersionMinor)
    } catch {}
}

Write-Host '[Проверка] Microsoft Visual C++ Redistributable отсутствует или устарел. Скачиваю и устанавливаю актуальную версию...'
Write-Host '[Проверка] Может появиться запрос прав администратора (UAC) - подтвердите его.'

$root = Split-Path -Parent $PSScriptRoot
$toolsDir = Join-Path $root 'tools'
$installer = Join-Path $toolsDir 'vc_redist.x64.exe'
$exitCode = 1
$installError = ''

try {
    # Always fetch the current installer when an install/update is needed:
    # a cached copy may itself be outdated.
    Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
    $download = Join-Path $env:TEMP ('vc_redist-' + [guid]::NewGuid().ToString('N') + '.exe')
    try {
        try {
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        } catch {}
        Invoke-WebRequest -Uri $RedistUrl -OutFile $download -UseBasicParsing
        $signature = Get-AuthenticodeSignature -LiteralPath $download
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Microsoft Corporation') {
            throw 'Downloaded installer does not have a valid Microsoft signature.'
        }
        Move-Item -LiteralPath $download -Destination $installer -Force
    } finally {
        Remove-Item -LiteralPath $download -Force -ErrorAction SilentlyContinue
    }

    $process = Start-Process -FilePath $installer -ArgumentList '/install', '/quiet', '/norestart' -Wait -PassThru
    $exitCode = $process.ExitCode
} catch {
    $installError = $_.Exception.Message
}

if (Test-VCRuntime) {
    Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    if ($exitCode -eq 3010 -or $exitCode -eq 1641) {
        Write-Host '[Проверка] Microsoft Visual C++ Redistributable установлен. Рекомендуется перезагрузить Windows.'
    } else {
        Write-Host '[Проверка] Microsoft Visual C++ Redistributable готов к работе.'
    }
    exit 0
}

if ($exitCode -eq 3010 -or $exitCode -eq 1641) {
    Write-Host ''
    Write-Host '============================================================'
    Write-Host 'ТРЕБУЕТСЯ ПЕРЕЗАГРУЗКА WINDOWS'
    Write-Host '============================================================'
    Write-Host 'Microsoft Visual C++ Redistributable установлен, но Windows должен'
    Write-Host 'завершить установку после перезагрузки.'
    Write-Host 'Что сделать: перезагрузите Windows и снова запустите start.bat.'
    Write-Host '============================================================'
    exit 1
}

Show-VCRuntimeError -ExitCode $exitCode -TechnicalDetail $installError
exit 1
