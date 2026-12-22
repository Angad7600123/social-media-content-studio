param(
    [switch]$OpenDashboard
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$python = Join-Path $projectRoot '.venv313\Scripts\python.exe'
$n8n = Join-Path $env:APPDATA 'npm\node_modules\n8n\bin\n8n'
$nodeExe = (Get-Command node -ErrorAction SilentlyContinue).Source
if (-not $nodeExe) {
    $nodeExe = Join-Path $env:ProgramFiles 'nodejs\node.exe'
}
if (-not $env:STUDIO_ROOT) {
    $env:STUDIO_ROOT = Join-Path $env:USERPROFILE 'Documents\n8n\studio-data'
}
if (-not $env:STUDIO_CONTENT_ROOT) {
    $env:STUDIO_CONTENT_ROOT = [Environment]::GetEnvironmentVariable('STUDIO_CONTENT_ROOT', 'User')
}
if (-not $env:STUDIO_CONTENT_ROOT -and (Test-Path -LiteralPath 'D:\Social Contents')) {
    $env:STUDIO_CONTENT_ROOT = 'D:\Social Contents'
}
$env:STUDIO_PHONE_MEDIA_ENABLED = '1'
if (-not $env:N8N_USER_FOLDER) {
    $env:N8N_USER_FOLDER = Join-Path $env:USERPROFILE 'Documents\n8n\data'
}
$env:N8N_LISTEN_ADDRESS = '127.0.0.1'
$env:N8N_DIAGNOSTICS_ENABLED = 'false'
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_NO_CLOUD = '1'
Write-Host 'Starting Content Studio services...' -ForegroundColor Cyan
$phoneAutostart = Join-Path $projectRoot 'studio\phone_media\receiver_autostart.py'
if ((Test-Path -LiteralPath $phoneAutostart) -and $env:STUDIO_CONTENT_ROOT) {
    Push-Location -LiteralPath $projectRoot
    try {
        $rxOut = & $python -m studio.phone_media.receiver_autostart --content-root $env:STUDIO_CONTENT_ROOT
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  Phone receiver: $rxOut" -ForegroundColor Green
        } else {
            Write-Warning 'The optional paired phone receiver did not start (check Tailscale is connected).'
        }
    } finally {
        Pop-Location
    }
}
$ollama = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'

function Test-LocalService($uri) {
    try {
        $result = Invoke-WebRequest -Uri $uri -TimeoutSec 2 -UseBasicParsing
        return $result.StatusCode -eq 200
    } catch { return $false }
}

if (-not (Test-LocalService 'http://127.0.0.1:8765/health')) {
    Start-Process -FilePath $python -ArgumentList @('-B', '-m', 'uvicorn', 'studio.app:app', '--host', '127.0.0.1', '--port', '8765') -WorkingDirectory $projectRoot -WindowStyle Hidden
}
if (-not (Test-LocalService 'http://127.0.0.1:5678/healthz/readiness')) {
    Start-Process -FilePath $nodeExe -ArgumentList @(('"' + $n8n + '"'), 'start') -WorkingDirectory $projectRoot -WindowStyle Hidden
}
if ((Test-Path -LiteralPath $ollama) -and -not (Test-LocalService 'http://127.0.0.1:11434/api/tags')) {
    Start-Process -FilePath $ollama -ArgumentList 'serve' -WindowStyle Hidden
}
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    $studioOk = Test-LocalService 'http://127.0.0.1:8765/health'
    $n8nOk = Test-LocalService 'http://127.0.0.1:5678/healthz/readiness'
    if ($studioOk -and $n8nOk) {
        $ollamaOk = Test-LocalService 'http://127.0.0.1:11434/api/tags'
        Write-Host '  Studio dashboard: http://127.0.0.1:8765/phone-media (ready)' -ForegroundColor Green
        Write-Host '  n8n:              http://127.0.0.1:5678 (ready)' -ForegroundColor Green
        Write-Host ("  Ollama local AI:  " + $(if ($ollamaOk) { 'ready' } else { 'not running' })) -ForegroundColor $(if ($ollamaOk) { 'Green' } else { 'Yellow' })
        Write-Output 'Studio and n8n are ready.'
        if ($OpenDashboard) {
            Start-Process 'http://127.0.0.1:8765/phone-media'
            Start-Sleep -Seconds 2
        }
        exit 0
    }
    Start-Sleep -Seconds 1
}
Write-Host 'Studio or n8n did not become ready within 60 seconds.' -ForegroundColor Red
if ($OpenDashboard) { Read-Host 'Press Enter to close' }
throw 'The studio or n8n did not become ready. Check the service status and try again.'
