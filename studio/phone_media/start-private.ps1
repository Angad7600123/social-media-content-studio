$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $projectRoot '.venv313\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Studio Python environment is missing.' }
if (-not $env:PHONE_MEDIA_CONTENT_ROOT) {
    $env:PHONE_MEDIA_CONTENT_ROOT = [Environment]::GetEnvironmentVariable('STUDIO_CONTENT_ROOT', 'User')
}
if (-not $env:PHONE_MEDIA_CONTENT_ROOT) { throw 'Set PHONE_MEDIA_CONTENT_ROOT to the content folder.' }
Push-Location -LiteralPath $projectRoot
try {
    & $python -m uvicorn studio.phone_media.private_worker:app --host 127.0.0.1 --port 8767
} finally {
    Pop-Location
}
