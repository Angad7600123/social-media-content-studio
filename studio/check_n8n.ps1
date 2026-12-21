param([switch]$StoryBusinessOnly, [switch]$Storyboard, [switch]$Assembly, [switch]$ProviderMock)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$env:N8N_USER_FOLDER = Join-Path $PSScriptRoot 'n8n-test'
$env:N8N_LISTEN_ADDRESS = '127.0.0.1'
$env:N8N_PORT = '15678'
$env:N8N_RUNNERS_BROKER_PORT = '15679'
$env:N8N_DIAGNOSTICS_ENABLED = 'false'
$env:N8N_VERSION_NOTIFICATIONS_ENABLED = 'false'
$env:STUDIO_ROOT = Join-Path $PSScriptRoot ('test-media-' + [guid]::NewGuid().ToString())
$env:STUDIO_WHISPER_MODEL = Join-Path $PSScriptRoot 'data\models\whisper-tiny'
$python = Join-Path $root '.venv313\Scripts\python.exe'
$ffmpeg = & $python -c 'import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())'
$inbox = Join-Path $env:STUDIO_ROOT 'inbox'
New-Item -ItemType Directory -Force -Path $inbox | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'sample-speech.wav') -Destination (Join-Path $inbox 'voice.wav')
$clip = Join-Path $inbox 'synthetic.mp4'
& $ffmpeg -y -f lavfi -i 'color=c=blue:s=320x240:r=30' -i (Join-Path $PSScriptRoot 'sample-speech.wav') -shortest -c:v libx264 -c:a aac $clip 2>$null
if ($ProviderMock) {
    $mockFile = Join-Path $env:STUDIO_ROOT 'mock-worker.py'
    @"
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
import studio.generation as generation
import uvicorn
counter = {'status': 0}
def fake_provider(args, timeout=90):
    with (Path(os.environ['STUDIO_ROOT']) / 'provider-calls.jsonl').open('a', encoding='utf-8') as f:
        f.write(json.dumps(args) + '\n')
    if args[1] == 'cost': return {'credits': 3}
    if args[1] == 'create': return ['synthetic-provider-job']
    counter['status'] += 1
    return {'status': 'in_progress' if counter['status'] == 1 else 'completed', 'result_url': 'https://example.invalid/test.mp4'}
generation.invoke = fake_provider
uvicorn.run('studio.app:app', host='127.0.0.1', port=18765)
"@ | Set-Content -LiteralPath $mockFile -Encoding utf8
    $worker = Start-Process -FilePath $python -ArgumentList @(('"' + $mockFile + '"')) -WorkingDirectory $root -WindowStyle Hidden -PassThru
} else {
    $worker = Start-Process -FilePath $python -ArgumentList @('-m','uvicorn','studio.app:app','--host','127.0.0.1','--port','18765') -WorkingDirectory $root -WindowStyle Hidden -PassThru
}
$n8nBin = 'C:\Users\singh\AppData\Roaming\npm\node_modules\n8n\bin\n8n'
$server = Start-Process -FilePath 'C:\Program Files\nodejs\node.exe' -ArgumentList @(('"' + $n8nBin + '"'),'start') -WorkingDirectory $root -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $PSScriptRoot 'test-n8n.log') -RedirectStandardError (Join-Path $PSScriptRoot 'test-n8n-error.log')
try {
    $ready = $false
    for ($i=0; $i -lt 80; $i++) {
        Start-Sleep -Seconds 1
        try {
            $response = Invoke-WebRequest 'http://127.0.0.1:15678/healthz/readiness' -TimeoutSec 1
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch {}
    }
    if (-not $ready) { throw 'Isolated n8n instance did not become ready' }
    Start-Sleep -Seconds 15
    $base = 'http://127.0.0.1:15678/form/'
    $seriesStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string 'field-0=Test series' --form-string 'field-1=Test world' --form-string 'field-2={}' ($base + 'e19c0293-080f-4568-b0a0-1da27670efc7')
    if ($seriesStatus -notin @('200','302','303')) { throw "Series form returned HTTP $seriesStatus" }
    $series = @(Invoke-RestMethod 'http://127.0.0.1:18765/story/series')
    if ($series.Count -ne 1) { throw 'Series not saved' }
    $seriesId = $series[0].id
    $episodeStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=$seriesId") --form-string 'field-1=Test episode' --form-string 'field-2=Test ending' --form-string 'field-3={}' ($base + '5156c765-e5ea-4c1a-b576-2ee638ee6208')
    if ($episodeStatus -notin @('200','302','303')) { throw "Episode form returned HTTP $episodeStatus" }
    $episodes = @(Invoke-RestMethod 'http://127.0.0.1:18765/story/episodes')
    if ($episodes.Count -ne 1 -or $episodes[0].status -ne 'draft') { throw 'Episode draft not saved' }
    $episodeId = $episodes[0].id
    if ($Storyboard) {
        $storyboardStatus = & curl.exe -s -o NUL -w '%{http_code}' --max-time 600 --form-string ("field-0=$episodeId") --form-string 'field-1=Two concise shots' ($base + '571b0b6a-ddcd-4d7a-842d-e093602b5664')
        if ($storyboardStatus -notin @('200','302','303')) { throw "Storyboard form returned HTTP $storyboardStatus" }
        $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
        if ($dashboard.Content -notmatch '/story/storyboards/[0-9a-f-]+') { throw 'Storyboard was not saved' }
    }
    if ($Assembly) {
        $media = Invoke-RestMethod 'http://127.0.0.1:18765/ingest' -Method Post -ContentType 'application/json' -Body '{"filename":"synthetic.mp4"}'
        $mediaId = $media.id
        Invoke-RestMethod ("http://127.0.0.1:18765/media/" + $mediaId + "/analyze") -Method Post | Out-Null
        $voice = Invoke-RestMethod 'http://127.0.0.1:18765/ingest' -Method Post -ContentType 'application/json' -Body '{"filename":"voice.wav"}'
        $voiceId = $voice.id
        $script = 'import sqlite3,json,os,sys; p=os.path.join(os.environ["STUDIO_ROOT"],"studio.sqlite"); c=sqlite3.connect(p); board={"title":"Test","summary":"Test","shots":[{"description":"One","duration_seconds":2.5,"narration":"Hello","visual_prompt":"One"},{"description":"Two","duration_seconds":2.5,"narration":"Again","visual_prompt":"Two"}]}; c.execute("INSERT INTO storyboards VALUES (?,?,?,?,?)",("assembly-board","assembly-board",sys.argv[1],"{}",json.dumps(board))); c.commit()'
        & $python -c $script $episodeId
        if ($LASTEXITCODE -ne 0) { throw 'Could not create storyboard fixture' }
        $mediaLines = "$mediaId`n$mediaId"
        $assemblyStatus = & curl.exe -s -o NUL -w '%{http_code}' --max-time 180 --form-string 'field-0=assembly-board' --form-string ("field-1=$mediaLines") --form-string 'field-2=fade' --form-string ("field-3=$voiceId") ($base + 'ad344a9c-8eae-451a-8546-192cf2cfdb50')
        if ($assemblyStatus -notin @('200','302','303')) { throw "Storyboard assembly returned HTTP $assemblyStatus" }
        $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 5
        if ($dashboard.Content -notmatch '/story/assemblies/([0-9a-f-]+)') { throw 'Storyboard preview not ready' }
        $assembledId = $Matches[1]
        $assemblyRecord = Invoke-RestMethod ("http://127.0.0.1:18765/story/assemblies/" + $assembledId)
        if ($assemblyRecord.manifest.media_ids.Count -ne 2 -or $assemblyRecord.storyboard.shots[1].narration -ne 'Again' -or $assemblyRecord.manifest.narration_media_id -ne $voiceId) { throw 'Storyboard provenance is incomplete' }
        $scriptText = Invoke-WebRequest ("http://127.0.0.1:18765/jobs/" + $assembledId + "/files/planned-narration.srt")
        if ($scriptText.Content -notmatch 'Again') { throw 'Planned narration file missing' }
    }
    $approvalStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=$episodeId") ($base + '9d581ec9-bcda-489a-8397-4475f441ffe1')
    if ($approvalStatus -notin @('200','302','303')) { throw "Continuity form returned HTTP $approvalStatus" }
    $series = Invoke-RestMethod ("http://127.0.0.1:18765/story/series/" + $seriesId)
    if ($series.version -ne 1) { throw 'Approved episode did not advance the state' }
    if ($StoryBusinessOnly) {
        $sources = '[{"title":"Test source","location":"local record"}]'
        $claims = '[{"text":"Test claim","kind":"factual","source_numbers":[1]}]'
        $businessStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string 'field-0=Test explainer' --form-string 'field-1=Test takeaway' --form-string ("field-2=$sources") --form-string ("field-3=$claims") ($base + '656464bd-c469-4473-81bb-cbd603959f2f')
        if ($businessStatus -notin @('200','302','303')) { throw "Business form returned HTTP $businessStatus" }
        $dossiers = @(Invoke-RestMethod 'http://127.0.0.1:18765/business/dossiers')
        if ($dossiers.Count -ne 1) { throw 'Business dossier not saved' }
        $dossierId = $dossiers[0].id
        $reviewStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=$dossierId") --form-string 'field-1=approved' --form-string 'field-2=Checked test source' ($base + '821b9d89-2912-4ef8-be7f-cdd8cef87db9')
        if ($reviewStatus -notin @('200','302','303')) { throw "Business review returned HTTP $reviewStatus" }
        $dossier = Invoke-RestMethod ("http://127.0.0.1:18765/business/dossiers/" + $dossierId)
        if ($dossier.status -ne 'approved') { throw 'Business review was not recorded' }
        $shotStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string 'field-0=test_model' --form-string 'field-1=Test shot only' --form-string 'field-2=5' ($base + 'f699ce53-ffc8-4f38-9810-28a7691257fc')
        if ($shotStatus -notin @('200','302','303')) { throw "Shot draft form returned HTTP $shotStatus" }
        $shots = @(Invoke-RestMethod 'http://127.0.0.1:18765/generation/shots')
        if ($shots.Count -ne 1 -or $shots[0].state -ne 'draft') { throw 'Shot was not safely saved as a draft' }
        if ($ProviderMock) {
            $payload = '{"request_id":"mock-shot","model":"test_model","prompt":"test","duration":5}'
            $prepared = Invoke-RestMethod 'http://127.0.0.1:18765/generation/shots' -Method Post -ContentType 'application/json' -Body $payload
            $quoted = Invoke-RestMethod ("http://127.0.0.1:18765/generation/shots/" + $prepared.id + "/quote") -Method Post
            $submitStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=" + $prepared.id) --form-string ("field-1=" + $quoted.quote_id) ($base + '71f6bad2-afce-48a9-8593-050a4234b630')
            if ($submitStatus -notin @('200','302','303')) { throw "Shot submission form returned HTTP $submitStatus" }
            $finished = $false
            for ($j=0; $j -lt 25; $j++) {
                Start-Sleep -Seconds 2
                $record = Invoke-RestMethod ("http://127.0.0.1:18765/generation/shots/" + $prepared.id)
                if ($record.result.status -eq 'completed') { $finished = $true; break }
            }
            if (-not $finished) { throw 'Automatic provider status polling did not finish' }
            $calls = Get-Content (Join-Path $env:STUDIO_ROOT 'provider-calls.jsonl') | ForEach-Object { ,(ConvertFrom-Json $_) }
            if (@($calls | Where-Object { $_[1] -eq 'create' }).Count -ne 1) { throw 'Provider job was submitted more than once' }
            if (@($calls | Where-Object { $_[1] -eq 'get' }).Count -lt 2) { throw 'Provider status was not polled' }
        }
        'n8n story continuity and business source review passed.'
        exit 0
    }
    $uri = 'http://127.0.0.1:15678/form/cb938f06-352d-4fa0-8e10-59cf3611c001'
    $page = Invoke-WebRequest $uri -TimeoutSec 5
    if ($page.StatusCode -ne 200) { throw 'Form did not load' }
    $status = & curl.exe -s -o NUL -w '%{http_code}' -F 'field-0=synthetic.mp4' -F 'field-1=3' -F 'field-2=fade' $uri
    if ($status -notin @('200','302','303')) { throw "Form submission returned HTTP $status" }
    for ($i=0; $i -lt 90; $i++) {
        Start-Sleep -Seconds 1
        $dashboard = Invoke-WebRequest 'http://127.0.0.1:18765/' -TimeoutSec 3
        if ($dashboard.Content -match '<code>([0-9a-f-]+)</code> needs_review') {
            $jobId = $Matches[1]
            $media = Invoke-RestMethod 'http://127.0.0.1:18765/media'
            $mediaId = $media[0].id
            $json = '[{"media_id":"' + $mediaId + '","start":0,"end":1}]'
            $revisionUri = 'http://127.0.0.1:15678/form/c0c7bfb8-653d-46e1-ad99-1cf780f3a361'
            $revisionStatus = & curl.exe -s -o NUL -w '%{http_code}' -F ("field-0=$jobId") --form-string ("field-1=$json") -F 'field-2=Shorter opening' $revisionUri
            if ($revisionStatus -notin @('200','302','303')) { throw "Revision form returned HTTP $revisionStatus" }
            $previewJob = Invoke-RestMethod "http://127.0.0.1:18765/jobs/$jobId"
            $reviewUri = 'http://127.0.0.1:15678/form/9e6f3b12-07d4-4a17-889a-bd27976645e2'
            $reviewStatus = & curl.exe -s -o NUL -w '%{http_code}' -F ("field-0=$jobId") -F ("field-1=" + $previewJob.preview_sha256) -F 'field-2=Test review' $reviewUri
            if ($reviewStatus -notin @('200','302','303')) { throw "Review form returned HTTP $reviewStatus" }
            $job = Invoke-RestMethod "http://127.0.0.1:18765/jobs/$jobId"
            if ($job.state -ne 'completed' -or -not (Test-Path -LiteralPath $job.output)) {
                throw "Final export did not complete: $($job.state)"
            }
            $pubStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=$jobId") --form-string 'field-1=youtube' --form-string 'field-2=Test title' --form-string 'field-3=Test caption' ($base + 'af029287-10b4-4c8e-a396-407bfce54b68')
            if ($pubStatus -notin @('200','302','303')) { throw "Publishing draft form returned HTTP $pubStatus" }
            $pubs = @(Invoke-RestMethod 'http://127.0.0.1:18765/publishing/drafts')
            if ($pubs.Count -ne 1) { throw 'Publishing draft not saved' }
            $pubId = $pubs[0].id
            $pubReviewStatus = & curl.exe -s -o NUL -w '%{http_code}' --form-string ("field-0=$pubId") --form-string 'field-1=Reviewed test' ($base + '729708a1-dfc7-4dde-86fc-3b36dfb71f42')
            if ($pubReviewStatus -notin @('200','302','303')) { throw "Publishing review form returned HTTP $pubReviewStatus" }
            $publication = Invoke-RestMethod ("http://127.0.0.1:18765/publishing/drafts/" + $pubId)
            if ($publication.status -ne 'reviewed') { throw 'Publishing review was not recorded' }
            'n8n intake, local preview, approval and final export passed.'
            exit 0
        }
    }
    throw 'Local production did not reach review'
} finally {
    Stop-Process -Id $server.Id -ErrorAction SilentlyContinue
    Stop-Process -Id $worker.Id -ErrorAction SilentlyContinue
}
