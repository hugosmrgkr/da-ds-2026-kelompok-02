# Validasi dataset final notebook. Rekonsiliasi bersifat read-only.
param(
    [string]$NotebookDir = 'data/private/notebook_work',
    [switch]$Reconcile
)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $python = Join-Path $root '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) { $python = 'python' }
    $options = @('-B', '-m', 'etl.import_data', '--notebook-dir', $NotebookDir)
    if ($Reconcile) { $options += '--reconcile' }
    & $python @options
    if ($LASTEXITCODE -ne 0) { throw 'Validasi atau rekonsiliasi batch gagal.' }
} finally { Pop-Location }
