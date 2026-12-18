param(
    [switch]$Heavy,
    [string]$Path = ""
)

# Запуск тестов Standard Scanlate из корня проекта.
#   .\scripts\test.ps1          — быстрый контур (unit/api, без ML)
#   .\scripts\test.ps1 -Heavy   — тяжёлый контур (реальные веса/GPU, вручную)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Окружение .venv не найдено. Выполните: uv sync"
}
$marker = if ($Heavy) { "heavy" } else { "not heavy" }
$argsList = @("-m", "pytest", "-m", $marker)
if ($Path) { $argsList += $Path }
& $python @argsList
exit $LASTEXITCODE
