$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv313\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw 'The studio Python environment is missing. See studio/README.md.'
}
& $python -m uvicorn studio.app:app --host 127.0.0.1 --port 8765 --app-dir $projectRoot
