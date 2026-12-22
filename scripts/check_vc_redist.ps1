# Ensures Microsoft Visual C++ 2015-2022 Redistributable (x64) is installed and recent enough.
# PyTorch 2.9.x is built with MSVC 14.42 and uses constexpr std::mutex, so an older
# msvcp140.dll (before 14.40) makes `import torch` fail with WinError 1114 on c10.dll.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$RedistUrl = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$RequiredDlls = @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll')
$MinVersionMajor = 14
$MinVersionMinor = 40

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

if (-not [Environment]::Is64BitOperatingSystem) {
    Write-Host '[Error] Windows x64 is required.'
    exit 1
}

if (Test-VCRuntime) {
    exit 0
}

$msvcpPath = Join-Path (Join-Path $env:SystemRoot 'System32') 'msvcp140.dll'
if (Test-Path -LiteralPath $msvcpPath -PathType Leaf) {
    try {
        $msvcpInfo = [System.Diagnostics.FileVersionInfo]::GetVersionInfo($msvcpPath)
        Write-Host ("[prereq] msvcp140.dll is outdated ({0}); version {1}.{2}+ is required." -f $msvcpInfo.FileVersion, $MinVersionMajor, $MinVersionMinor)
    } catch {}
}

Write-Host '[prereq] Microsoft Visual C++ Redistributable is missing or outdated. Installing/updating...'
Write-Host '[prereq] A Windows administrator permission prompt (UAC) may appear.'

$root = Split-Path -Parent $PSScriptRoot
$toolsDir = Join-Path $root 'tools'
$installer = Join-Path $toolsDir 'vc_redist.x64.exe'
$exitCode = 1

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
    Write-Host ("[Error] Could not install Microsoft Visual C++ Redistributable: " + $_.Exception.Message)
}

if (Test-VCRuntime) {
    Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    if ($exitCode -eq 3010 -or $exitCode -eq 1641) {
        Write-Host '[prereq] Microsoft Visual C++ Redistributable is installed. A Windows restart is recommended.'
    } else {
        Write-Host '[prereq] Microsoft Visual C++ Redistributable is ready.'
    }
    exit 0
}

if ($exitCode -eq 3010 -or $exitCode -eq 1641) {
    Write-Host '[Error] Microsoft Visual C++ Redistributable was installed, but Windows must be restarted first.'
    Write-Host 'Restart Windows and run start.bat again.'
    exit 1
}

Write-Host ("[Error] Microsoft Visual C++ Redistributable is not installed or is outdated (msvcp140.dll {0}.{1}+ required)." -f $MinVersionMajor, $MinVersionMinor)
Write-Host 'Install it manually from https://aka.ms/vs/17/release/vc_redist.x64.exe and run start.bat again.'
if ($exitCode -ne 0) {
    Write-Host ("Installer exit code: " + $exitCode)
}
exit 1
