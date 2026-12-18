"""A local, human-reviewed source and claim record for business explainers."""
import json
import os
import shutil
import subprocess
import threading
import uuid
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator

class Source(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    location: str = Field(min_length=1, max_length=2000)
    notes: str = Field(default='', max_length=5000)

class Claim(BaseModel):
    text: str = Field(min_length=1, max_length=3000)
    kind: Literal['factual', 'personal_experience', 'opinion']
    source_numbers: list[int] = Field(default_factory=list, max_length=20)

class Dossier(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    takeaway: str = Field(min_length=1, max_length=3000)
    sources: list[Source] = Field(default_factory=list, max_length=50)
    claims: list[Claim] = Field(min_length=1, max_length=100)

    @model_validator(mode='after')
    def references_exist(self):
        for claim in self.claims:
            if any(index < 1 or index > len(self.sources) for index in claim.source_numbers):
                raise ValueError('Source numbers must refer to entries in the supplied source list, starting at 1')
        return self

class ReviewDecision(BaseModel):
    decision: Literal['approved', 'needs_changes']
    notes: str = Field(min_length=1, max_length=5000)

class GraphicRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    kind: Literal['claim', 'takeaway']
    claim_number: int | None = Field(default=None, ge=1, le=100)
    duration_seconds: int = Field(default=5, ge=2, le=15)

    @model_validator(mode='after')
    def validate_choice(self):
        if (self.kind == 'claim') != (self.claim_number is not None):
            raise ValueError('Choose a claim number only for a claim graphic')
        return self


graphic_lock = threading.Lock()

# Values arrive via stdin as JSON, never as PowerShell source.
GRAPHIC_SCRIPT = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$item = [Console]::In.ReadToEnd() | ConvertFrom-Json
$bitmap = New-Object System.Drawing.Bitmap(1080,1920)
$g = [System.Drawing.Graphics]::FromImage($bitmap)
try {
  $g.Clear([System.Drawing.Color]::FromArgb(16,25,43))
  $g.TextRenderingHint = [System.Drawing.Text.TextRenderingHint]::AntiAliasGridFit
  $accent = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(83,210,199))
  $white = [System.Drawing.Brushes]::White
  $muted = New-Object System.Drawing.SolidBrush([System.Drawing.Color]::FromArgb(190,203,218))
  $titleFont = New-Object System.Drawing.Font('Arial',38,[System.Drawing.FontStyle]::Bold)
  $bodyFont = New-Object System.Drawing.Font('Arial',64,[System.Drawing.FontStyle]::Bold)
  $sourceFont = New-Object System.Drawing.Font('Arial',28,[System.Drawing.FontStyle]::Regular)
  $g.FillRectangle($accent,100,220,100,10)
  foreach ($part in @(@($item.title,$titleFont,100,280,880,200,$accent), @($item.body,$bodyFont,100,550,880,820,$white), @($item.source,$sourceFont,100,1550,880,210,$muted))) {
    $rect = New-Object System.Drawing.RectangleF([single]$part[2],[single]$part[3],[single]$part[4],[single]$part[5])
    $fit = $g.MeasureString([string]$part[0],$part[1],[int]$part[4])
    if ($fit.Height -gt $part[5]) { throw 'Graphic text is too long to fit. Shorten the selected record.' }
    $g.DrawString([string]$part[0],$part[1],$part[6],$rect)
  }
  $bitmap.Save([string]$item.path,[System.Drawing.Imaging.ImageFormat]::Png)
} finally { $g.Dispose(); $bitmap.Dispose() }
'''


def make_router(connect, lock, inbox, ffmpeg, ingest, analyze):
    router = APIRouter()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS business_dossiers (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_review', review_notes TEXT
        );
        CREATE TABLE IF NOT EXISTS business_graphics (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, dossier_id TEXT NOT NULL,
            input TEXT NOT NULL, state TEXT NOT NULL, media_id TEXT, error TEXT
        );
        ''')
        db.execute("UPDATE business_graphics SET state='failed',error='Interrupted; retry the same request' WHERE state='rendering'")

    @router.post('/business/dossiers')
    def create(body: Dossier):
        payload = body.model_dump_json()
        with lock, connect() as db:
            existing = db.execute('SELECT id,content FROM business_dossiers WHERE request_id=?', (body.request_id,)).fetchone()
            if existing:
                if json.loads(existing['content']) != json.loads(payload):
                    raise HTTPException(409, 'Request ID already used for different content')
                return {'id': existing['id'], 'existing': True}
            dossier_id = str(uuid.uuid4())
            db.execute('INSERT INTO business_dossiers(id,request_id,content) VALUES (?,?,?)', (dossier_id, body.request_id, payload))
        return {'id': dossier_id, 'existing': False}

    @router.get('/business/dossiers')
    def list_dossiers():
        with connect() as db:
            rows = db.execute('SELECT id,content,status FROM business_dossiers ORDER BY rowid DESC').fetchall()
        return [{'id': row['id'], 'title': json.loads(row['content'])['title'], 'status': row['status']} for row in rows]

    @router.get('/business/dossiers/{dossier_id}')
    def get(dossier_id: str):
        with connect() as db:
            row = db.execute('SELECT id,content,status,review_notes FROM business_dossiers WHERE id=?', (dossier_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Dossier not found')
        content = json.loads(row['content'])
        missing = [i + 1 for i, claim in enumerate(content['claims']) if claim['kind'] == 'factual' and not claim['source_numbers']]
        return {'id': row['id'], 'content': content, 'status': row['status'], 'review_notes': row['review_notes'],
                'unsourced_factual_claim_numbers': missing,
                'notice': 'Sources are provided by the user; inclusion does not verify that they support a claim.'}

    @router.post('/business/dossiers/{dossier_id}/review')
    def review(dossier_id: str, body: ReviewDecision):
        with lock, connect() as db:
            row = db.execute('SELECT content,status,review_notes FROM business_dossiers WHERE id=?', (dossier_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Dossier not found')
            if row['status'] != 'pending_review':
                if row['status'] == body.decision and row['review_notes'] == body.notes:
                    return {'id': dossier_id, 'status': body.decision, 'existing': True}
                raise HTTPException(409, 'This dossier already has a review; create a new dossier for changes')
            data = json.loads(row['content'])
            if body.decision == 'approved' and any(c['kind'] == 'factual' and not c['source_numbers'] for c in data['claims']):
                raise HTTPException(422, 'Factual claims need source references before approval')
            db.execute('UPDATE business_dossiers SET status=?,review_notes=? WHERE id=?', (body.decision, body.notes, dossier_id))
        return {'id': dossier_id, 'status': body.decision, 'existing': False}

    @router.post('/business/dossiers/{dossier_id}/graphics')
    def make_graphic(dossier_id: str, body: GraphicRequest):
        payload = body.model_dump_json()
        with graphic_lock:
            with lock, connect() as db:
                dossier = db.execute('SELECT content,status FROM business_dossiers WHERE id=?', (dossier_id,)).fetchone()
                if not dossier:
                    raise HTTPException(404, 'Dossier not found')
                if dossier['status'] != 'approved':
                    raise HTTPException(409, 'Review and approve the source record first')
                data = json.loads(dossier['content'])
                if body.kind == 'claim':
                    if body.claim_number > len(data['claims']):
                        raise HTTPException(422, 'Claim number is not in this source record')
                    claim = data['claims'][body.claim_number - 1]
                    text = claim['text']
                    source = 'Sources: ' + ', '.join(data['sources'][i-1]['title'] for i in claim['source_numbers']) if claim['source_numbers'] else claim['kind'].replace('_', ' ').title()
                else:
                    text, source = data['takeaway'], 'Takeaway — review for accuracy'
                existing = db.execute('SELECT * FROM business_graphics WHERE request_id=?', (body.request_id,)).fetchone()
                if existing and (existing['dossier_id'] != dossier_id or json.loads(existing['input']) != json.loads(payload)):
                    raise HTTPException(409, 'Request ID already used for another graphic')
                if existing and existing['state'] == 'ready':
                    return {'id': existing['id'], 'media_id': existing['media_id'], 'existing': True}
                graphic_id = existing['id'] if existing else str(uuid.uuid4())
                if existing:
                    db.execute("UPDATE business_graphics SET state='rendering',error=NULL WHERE id=?", (graphic_id,))
                else:
                    db.execute("INSERT INTO business_graphics(id,request_id,dossier_id,input,state) VALUES (?,?,?,?, 'rendering')", (graphic_id, body.request_id, dossier_id, payload))
            image_path = inbox / ('business-graphic-' + graphic_id + '.png')
            video_path = inbox / ('business-graphic-' + graphic_id + '.mp4')
            try:
                executable = shutil.which('powershell.exe')
                if not executable:
                    raise RuntimeError('Windows graphics support is unavailable')
                item = {'title': data['title'], 'body': text, 'source': source, 'path': str(image_path)}
                subprocess.run([executable, '-NoProfile', '-NonInteractive', '-Command', GRAPHIC_SCRIPT],
                               input=json.dumps(item, ensure_ascii=True), text=True, capture_output=True,
                               check=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                subprocess.run([ffmpeg(), '-y', '-loop', '1', '-i', str(image_path), '-t', str(body.duration_seconds),
                                '-r', '30', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', str(video_path)],
                               capture_output=True, check=True, timeout=180, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                media_id = ingest(video_path.name)['id']
                analyze(media_id)
            except Exception as exc:
                detail = (exc.stderr if isinstance(exc, subprocess.CalledProcessError) else str(exc))
                if isinstance(detail, bytes):
                    detail = detail.decode('utf-8', errors='replace')
                with connect() as db:
                    db.execute("UPDATE business_graphics SET state='failed',error=? WHERE id=?", ((detail or str(exc))[:1000], graphic_id))
                raise HTTPException(422, 'Could not render the graphic; check the graphic record and text length') from exc
            with connect() as db:
                db.execute("UPDATE business_graphics SET state='ready',media_id=?,error=NULL WHERE id=?", (media_id, graphic_id))
            return {'id': graphic_id, 'media_id': media_id, 'existing': False}

    @router.get('/business/dossiers/{dossier_id}/graphics')
    def list_graphics(dossier_id: str):
        with connect() as db:
            if not db.execute('SELECT 1 FROM business_dossiers WHERE id=?', (dossier_id,)).fetchone():
                raise HTTPException(404, 'Dossier not found')
            rows = db.execute('SELECT id,input,state,media_id,error FROM business_graphics WHERE dossier_id=? ORDER BY rowid', (dossier_id,)).fetchall()
        return [{**dict(row), 'input': json.loads(row['input'])} for row in rows]
    return router
