param([ValidateSet("local", "codex")][string]$Controller = "local")
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$env:N8N_USER_FOLDER = Join-Path $PSScriptRoot 'n8n-test'
$env:N8N_LISTEN_ADDRESS = '127.0.0.1'
$env:N8N_PORT = '15678'
$env:N8N_RUNNERS_BROKER_PORT = '15679'
$env:N8N_DIAGNOSTICS_ENABLED = 'false'
$env:STUDIO_ROOT = Join-Path $PSScriptRoot ('creative-test-' + [guid]::NewGuid().ToString())
$env:STUDIO_WHISPER_MODEL = Join-Path $PSScriptRoot 'data\models\whisper-tiny'
$python = Join-Path $root '.venv313\Scripts\python.exe'
$ffmpeg = & $python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'
$inbox = Join-Path $env:STUDIO_ROOT 'inbox'
New-Item -ItemType Directory -Force -Path $inbox | Out-Null
& $ffmpeg -y -f lavfi -i 'color=c=blue:s=320x240:r=30' -i (Join-Path $PSScriptRoot 'sample-speech.wav') -shortest -c:v libx264 -c:a aac (Join-Path $inbox 'synthetic.mp4') 2>$null
$worker = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','studio.app:app','--host','127.0.0.1','--port','18765') -WorkingDirectory $root -WindowStyle Hidden -PassThru
$bin = 'C:\Users\singh\AppData\Roaming\npm\node_modules\n8n\bin\n8n'
$server = Start-Process -FilePath 'C:\Program Files\nodejs\node.exe' -ArgumentList @(('"' + $bin + '"'),'start') -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $PSScriptRoot 'creative-n8n.log') -RedirectStandardError (Join-Path $PSScriptRoot 'creative-n8n-error.log')
try {
    $ready = $false
    for ($i=0; $i -lt 80; $i++) {
        Start-Sleep -Seconds 1
        try {
            if ((Invoke-WebRequest 'http://127.0.0.1:15678/healthz/readiness' -TimeoutSec 1).StatusCode -eq 200) { $ready = $true; break }
        } catch {}
    }
    if (-not $ready) { throw 'Isolated n8n instance did not become ready' }
    Start-Sleep -Seconds 15
    $analyse = 'http://127.0.0.1:15678/form/357f4eba-ec57-476f-b241-188b514f808a'
    $status = & curl.exe -s -o NUL -w '%{http_code}' --max-time 180 -F 'field-0=synthetic.mp4' $analyse
    if ($status -notin @('200','302','303')) { throw "Analysis form returned HTTP $status" }
    $items = @(Invoke-RestMethod 'http://127.0.0.1:18765/media')
    if ($items.Count -ne 1) { throw 'Expected one analysed clip' }
    $id = $items[0].id
    $planUri = 'http://127.0.0.1:15678/form/a8b9c3d0-43b9-4bda-86bb-b27038a287d3'
    $status = & curl.exe -s -o NUL -w '%{http_code}' --max-time 600 -F ("field-0=$id") -F 'field-1=Create a short introduction based on the available footage.' -F 'field-2=5' -F ("field-3=$id") -F ("field-4=$Controller") $planUri
    if ($status -notin @('200','302','303')) { throw "Planning form returned HTTP $status" }
    $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
    if ($dashboard.Content -notmatch '/creative-plan/([0-9a-f-]+)') { throw 'Creative plan not found' }
    $planId = $Matches[1]
    $plan = Invoke-RestMethod ("http://127.0.0.1:18765/creative-plan/" + $planId)
    if ($plan.context.reference_ids[0] -ne $id -or $plan.context.controller -ne $Controller) { throw 'Reference or controller was not saved with the plan' }
    $revisionUri = 'http://127.0.0.1:15678/form/8588f0e8-a9d2-4ea1-a64a-87b529c8aeb4'
    $status = & curl.exe -s -o NUL -w '%{http_code}' --max-time 600 -F ("field-0=$planId") -F 'field-1=Keep the opening short and preserve the original audio.' $revisionUri
    if ($status -notin @('200','302','303')) { throw "Plan revision form returned HTTP $status" }
    $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
    if ($dashboard.Content -notmatch '/creative-plan/([0-9a-f-]+)') { throw 'Revised creative plan not found' }
    if ($Matches[1] -eq $planId) { throw 'Revision did not create a new plan' }
    $planId = $Matches[1]
    $revised = Invoke-RestMethod ("http://127.0.0.1:18765/creative-plan/" + $planId)
    if ($revised.context.reference_ids[0] -ne $id -or $revised.context.controller -ne $Controller) { throw 'Revision lost its reference or controller' }
    $renderUri = 'http://127.0.0.1:15678/form/479583f1-7954-44c5-a783-ddde0366d29a'
    $status = & curl.exe -s -o NUL -w '%{http_code}' --max-time 180 -F ("field-0=$planId") $renderUri
    if ($status -notin @('200','302','303')) { throw "Plan render form returned HTTP $status" }
    $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
    if ($dashboard.Content -notmatch '<code>([0-9a-f-]+)</code> needs_review') { throw 'Planned preview was not created' }
    $previewId = $Matches[1]
    $reviewUri = 'http://127.0.0.1:15678/form/6b8b30e5-d5a1-4c31-bd94-e95ec88f8193'
    $status = & curl.exe -s -o NUL -w '%{http_code}' --max-time 600 -F ("field-0=$previewId") -F 'field-1=Check the introduction' -F 'field-2=1' $reviewUri
    if ($status -notin @('200','302','303')) { throw "Preview review form returned HTTP $status" }
    $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
    if ($dashboard.Content -notmatch '<code>([0-9a-f-]+)</code> review_ready') { throw 'Preview review was not created' }
    $report = Invoke-RestMethod ("http://127.0.0.1:18765/quality-reviews/" + $Matches[1])
    if ($report.target_job_id -ne $previewId -or $report.frame_descriptions.Count -ne 1) { throw 'Review evidence did not match preview' }
    'n8n local analysis, planning, revision, rendering, and preview review passed.'
} finally {
    Stop-Process -Id $server.Id -ErrorAction SilentlyContinue
    Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue
}
