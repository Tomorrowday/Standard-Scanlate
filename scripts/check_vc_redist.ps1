# Ensures Microsoft Visual C++ 2015-2022 Redistributable (x64) is installed.
# PyTorch's c10.dll fails to load on a clean Windows without the VC++ runtime.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$RedistUrl = 'https://aka.ms/vs/17/release/vc_redist.x64.exe'
$RequiredDlls = @('vcruntime140.dll', 'vcruntime140_1.dll', 'msvcp140.dll')

function Test-VCRuntime {
    $systemDir = Join-Path $env:SystemRoot 'System32'
    foreach ($dll in $RequiredDlls) {
        if (-not (Test-Path -LiteralPath (Join-Path $systemDir $dll) -PathType Leaf)) {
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

Write-Host '[prereq] Microsoft Visual C++ Redistributable is missing. Installing...'
Write-Host '[prereq] A Windows administrator permission prompt (UAC) may appear.'

$root = Split-Path -Parent $PSScriptRoot
$toolsDir = Join-Path $root 'tools'
$installer = Join-Path $toolsDir 'vc_redist.x64.exe'
$exitCode = 1

try {
    if (-not (Test-Path -LiteralPath $installer -PathType Leaf)) {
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

Write-Host '[Error] Microsoft Visual C++ Redistributable is not installed.'
Write-Host 'Install it manually from https://aka.ms/vs/17/release/vc_redist.x64.exe and run start.bat again.'
if ($exitCode -ne 0) {
    Write-Host ("Installer exit code: " + $exitCode)
}
exit 1
