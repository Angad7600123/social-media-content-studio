"""Higgsfield text-to-video requests: quote, explicit approval, and durable tracking."""
import json
import hashlib
import http.client
import ipaddress
import socket
import ssl
import tempfile
import threading
import time
from urllib.parse import urljoin, urlsplit, urlunsplit
import os
import re
import subprocess
import uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

class ShotInput(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_]+$')
    prompt: str = Field(min_length=1, max_length=6000)
    duration: int = Field(ge=1, le=60)
    aspect_ratio: Literal['9:16', '16:9', '1:1', '4:3', '3:4', '21:9'] = '9:16'
    episode_id: str = Field(default='', max_length=100)
    storyboard_id: str = Field(default='', max_length=100)
    shot_number: int | None = Field(default=None, ge=1, le=30)

    @field_validator('prompt')
    @classmethod
    def protect_prompt(cls, value):
        # The Higgsfield CLI has an open report of silently truncating at blank lines.
        # Save the exact single-paragraph request for review before quoting.
        value = re.sub(r'\s*\n\s*', ' ', value).strip()
        if not value:
            raise ValueError('Prompt cannot be blank')
        return value

class StoryboardShotInput(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    storyboard_id: str
    shot_number: int = Field(ge=1, le=30)
    aspect_ratio: Literal['9:16', '16:9', '1:1', '4:3', '3:4', '21:9'] = '9:16'
    model: str = Field(min_length=1, max_length=100, pattern=r'^[A-Za-z0-9_]+$')

class StoryboardBatchInput(BaseModel):
    request_id: str = Field(min_length=1, max_length=100)
    storyboard_id: str
    models: list[str] = Field(min_length=1, max_length=30)
    aspect_ratio: Literal['9:16', '16:9', '1:1', '4:3', '3:4', '21:9'] = '9:16'

class BatchQuoteInput(BaseModel):
    shot_ids: list[str] = Field(min_length=1, max_length=30)

class ShotApproval(BaseModel):
    quote_id: str

class ReconcileInput(BaseModel):
    provider_job_id: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9_-]+$')


def invoke(args, timeout=90):
    cli = Path(os.environ.get('APPDATA', '')) / 'npm' / 'node_modules' / '@higgsfield' / 'cli' / 'vendor' / 'hf.exe'
    if not cli.is_file():
        raise HTTPException(503, 'Higgsfield CLI is not installed')
    try:
        result = subprocess.run([str(cli), *args, '--json'], capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HTTPException(503, 'Higgsfield command unavailable or timed out') from exc
    if result.returncode:
        error_text = (result.stderr or '').lower()
        category = next((label for text, label in (
            ('unauthorized', 'authorization rejected'), ('forbidden', 'access forbidden'),
            ('insufficient', 'insufficient credits or access'), ('timed out', 'provider request timed out'),
            ('unknown flag', 'unsupported parameter'), ('invalid', 'invalid input or provider response'),
            ('network', 'network error'), ('connection', 'connection error')) if text in error_text),
            'provider error; details not retained')
        raise HTTPException(502, f'Higgsfield command exited with code {result.returncode}: {category}')
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise HTTPException(502, 'Higgsfield returned an unexpected response') from exc


download_lock = threading.Lock()


def download_public_https(url, destination, limit=1024 * 1024 * 1024):
    """Stream a provider URL without sending credentials or reaching local networks."""
    for _ in range(5):
        parsed = urlsplit(url)
        try:
            port = parsed.port or 443
        except ValueError as exc:
            raise ValueError('Invalid output URL') from exc
        if parsed.scheme.lower() != 'https' or not parsed.hostname or parsed.username or parsed.password or port != 443:
            raise ValueError('Provider output must be a public HTTPS URL')
        host = parsed.hostname
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = list(dict.fromkeys(item[4][0] for item in infos))
        if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
            raise ValueError('Provider output is not on a public network')
        selected = addresses[0]
        class PinnedConnection(http.client.HTTPSConnection):
            def connect(self):
                raw = socket.create_connection((selected, port), timeout=self.timeout)
                self.sock = self._context.wrap_socket(raw, server_hostname=host)
        connection = PinnedConnection(host, port=port, timeout=60, context=ssl.create_default_context())
        target = urlunsplit(('', '', parsed.path or '/', parsed.query, ''))
        try:
            connection.request('GET', target, headers={'Accept': 'video/*,application/octet-stream'})
            response = connection.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader('Location')
                if not location:
                    raise ValueError('Provider returned an incomplete redirect')
                url = urljoin(url, location)
                continue
            if response.status != 200:
                raise ValueError('Provider output download failed')
            length = response.getheader('Content-Length')
            if length and int(length) > limit:
                raise ValueError('Provider output exceeds the download limit')
            total, start = 0, time.monotonic()
            with open(destination, 'wb') as target_file:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit or time.monotonic() - start > 900:
                        raise ValueError('Provider output exceeds download limits')
                    target_file.write(chunk)
            if total == 0:
                raise ValueError('Provider output was empty')
            return
        finally:
            connection.close()
    raise ValueError('Too many provider output redirects')


def make_router(connect, lock, ingest, analyze, inbox):
    router = APIRouter()
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS generation_shots (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, content TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'draft', quote TEXT, quote_id TEXT,
            provider_job_id TEXT, result TEXT
        )''')
        db.execute('CREATE TABLE IF NOT EXISTS generation_assets (shot_id TEXT PRIMARY KEY, media_id TEXT NOT NULL)')
        columns = {row[1] for row in db.execute('PRAGMA table_info(generation_shots)')}
        if 'submission_diagnostic' not in columns:
            db.execute('ALTER TABLE generation_shots ADD COLUMN submission_diagnostic TEXT')
        db.execute("UPDATE generation_shots SET state='reconciliation_required' WHERE state='submitting'")

    @router.post('/generation/shots')
    def create(body: ShotInput):
        payload = body.model_dump_json()
        with lock, connect() as db:
            existing = db.execute('SELECT id,content FROM generation_shots WHERE request_id=?', (body.request_id,)).fetchone()
            if existing:
                if json.loads(existing['content']) != json.loads(payload):
                    raise HTTPException(409, 'Request ID already used for different input')
                return {'id': existing['id'], 'existing': True}
            if body.episode_id and not db.execute('SELECT 1 FROM story_episodes WHERE id=?', (body.episode_id,)).fetchone():
                raise HTTPException(404, 'Episode not found')
            shot_id = str(uuid.uuid4())
            db.execute('INSERT INTO generation_shots(id,request_id,content) VALUES (?,?,?)', (shot_id, body.request_id, payload))
        return {'id': shot_id, 'existing': False}

    @router.post('/generation/from-storyboard')
    def from_storyboard(body: StoryboardShotInput):
        with connect() as db:
            board = db.execute('SELECT episode_id,output FROM storyboards WHERE id=?', (body.storyboard_id,)).fetchone()
        if not board:
            raise HTTPException(404, 'Storyboard not found')
        shots = json.loads(board['output'])['shots']
        if body.shot_number > len(shots):
            raise HTTPException(404, 'Shot number is not in this storyboard')
        shot = shots[body.shot_number - 1]
        duration = shot['duration_seconds']
        if not float(duration).is_integer():
            raise HTTPException(422, 'The selected shot duration must be a whole number of seconds')
        return create(ShotInput(request_id=body.request_id, model=body.model,
                                prompt=shot['visual_prompt'], duration=int(duration), episode_id=board['episode_id'],
                                storyboard_id=body.storyboard_id, shot_number=body.shot_number,
                                aspect_ratio=body.aspect_ratio))

    @router.post('/generation/from-storyboard/batch')
    def from_storyboard_batch(body: StoryboardBatchInput):
        with connect() as db:
            board = db.execute('SELECT output FROM storyboards WHERE id=?', (body.storyboard_id,)).fetchone()
        if not board:
            raise HTTPException(404, 'Storyboard not found')
        shots = json.loads(board['output'])['shots']
        if len(shots) != len(body.models):
            raise HTTPException(422, 'Choose one model ID for each storyboard shot')
        if any(not re.fullmatch(r'[A-Za-z0-9_]{1,100}', model) for model in body.models):
            raise HTTPException(422, 'One or more model IDs are invalid')
        if any(not float(shot['duration_seconds']).is_integer() for shot in shots):
            raise HTTPException(422, 'Each shot duration must be a whole number of seconds')
        base = hashlib.sha256(body.request_id.encode('utf-8')).hexdigest()
        results = []
        for index, model in enumerate(body.models, 1):
            result = from_storyboard(StoryboardShotInput(request_id=f'batch-{base}-{index}',
                                     storyboard_id=body.storyboard_id, shot_number=index, model=model,
                                     aspect_ratio=body.aspect_ratio))
            results.append({'shot_number': index, **result})
        return {'storyboard_id': body.storyboard_id, 'shots': results}

    @router.get('/generation/shots')
    def list_shots():
        with connect() as db:
            rows = db.execute('SELECT id,content,state FROM generation_shots ORDER BY rowid DESC').fetchall()
        return [{'id': r['id'], 'model': json.loads(r['content'])['model'], 'state': r['state']} for r in rows]

    @router.get('/generation/shots/{shot_id}')
    def get(shot_id: str):
        with connect() as db:
            row = db.execute('SELECT * FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Shot not found')
        with connect() as db:
            asset = db.execute('SELECT media_id FROM generation_assets WHERE shot_id=?', (shot_id,)).fetchone()
        return {'id': row['id'], 'content': json.loads(row['content']), 'state': row['state'], 'media_id': asset['media_id'] if asset else None,
                'quote': json.loads(row['quote']) if row['quote'] else None, 'quote_id': row['quote_id'],
                'provider_job_id': row['provider_job_id'], 'result': json.loads(row['result']) if row['result'] else None,
                'submission_diagnostic': row['submission_diagnostic'],
                'notice': 'Text-only request. Line breaks are converted to spaces to avoid a reported CLI truncation issue; review the saved prompt. Approval applies only to this exact shot and quote.'}

    @router.post('/generation/shots/{shot_id}/quote')
    def quote(shot_id: str):
        with lock, connect() as db:
            row = db.execute('SELECT content,state FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Shot not found')
            if row['state'] not in ('draft','quoted'):
                raise HTTPException(409, 'This shot cannot be quoted again')
            content = json.loads(row['content'])
            quote_data = invoke(['generate','cost',content['model'],'--prompt',content['prompt'],'--duration',str(content['duration'])] + (['--aspect_ratio', content['aspect_ratio']] if content.get('aspect_ratio') else []))
            quote_id = str(uuid.uuid4())
            db.execute("UPDATE generation_shots SET state='quoted',quote=?,quote_id=? WHERE id=?", (json.dumps(quote_data), quote_id, shot_id))
        return {'id': shot_id, 'quote_id': quote_id, 'quote': quote_data}

    @router.post('/generation/quote-batch')
    def quote_batch(body: BatchQuoteInput):
        if len(set(body.shot_ids)) != len(body.shot_ids):
            raise HTTPException(422, 'Do not repeat a shot ID')
        results = []
        # Quotes are persisted per shot. A later failure leaves earlier quotes
        # available for review, and no generation is submitted.
        for shot_id in body.shot_ids:
            results.append(quote(shot_id))
        return {'quotes': results}

    @router.post('/generation/shots/{shot_id}/submit')
    def submit(shot_id: str, approval: ShotApproval):
        with lock, connect() as db:
            row = db.execute('SELECT content,state,quote,quote_id,provider_job_id FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Shot not found')
            if row['state'] == 'submitted' and row['quote_id'] == approval.quote_id:
                return {'id': shot_id, 'state': 'submitted', 'provider_job_id': row['provider_job_id'], 'existing': True}
            if row['state'] != 'quoted' or not row['quote_id'] or row['quote_id'] != approval.quote_id:
                raise HTTPException(409, 'Review and approve the current quote before submitting')
            content = json.loads(row['content'])
            latest_quote = invoke(['generate','cost',content['model'],'--prompt',content['prompt'],'--duration',str(content['duration'])] + (['--aspect_ratio', content['aspect_ratio']] if content.get('aspect_ratio') else []))
            if latest_quote != json.loads(row['quote']):
                raise HTTPException(409, 'The provider quote changed; request and review a new quote')
            db.execute("UPDATE generation_shots SET state='submitting' WHERE id=?", (shot_id,))
        try:
            response = invoke(['generate','create',content['model'],'--prompt',content['prompt'],'--duration',str(content['duration'])] + (['--aspect_ratio', content['aspect_ratio']] if content.get('aspect_ratio') else []))
            if not isinstance(response, list) or len(response) != 1 or not isinstance(response[0], str) or not re.fullmatch(r'[A-Za-z0-9_-]+', response[0]):
                raise ValueError('Unexpected job identifier')
            provider_id = response[0]
        except Exception as exc:
            if isinstance(exc, HTTPException):
                diagnostic = str(exc.detail)
            elif isinstance(exc, ValueError):
                diagnostic = 'Provider response did not contain an expected job identifier'
            else:
                diagnostic = 'Submission failed before a job identifier could be confirmed'
            with connect() as db:
                db.execute("UPDATE generation_shots SET state='reconciliation_required',submission_diagnostic=? WHERE id=?", (diagnostic, shot_id))
            raise HTTPException(502, 'Submission may have reached Higgsfield. Check your Higgsfield job history before retrying.') from exc
        with connect() as db:
            db.execute("UPDATE generation_shots SET state='submitted',provider_job_id=?,submission_diagnostic=NULL WHERE id=?", (provider_id, shot_id))
        return {'id': shot_id, 'state': 'submitted', 'provider_job_id': provider_id, 'existing': False}

    @router.post('/generation/shots/{shot_id}/reconcile')
    def reconcile(shot_id: str, body: ReconcileInput):
        """Attach a provider job the user identified after an ambiguous submit."""
        with lock, connect() as db:
            row = db.execute('SELECT content,state,provider_job_id FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Shot not found')
            if row['state'] == 'submitted' and row['provider_job_id'] == body.provider_job_id:
                return {'id': shot_id, 'state': 'submitted', 'existing': True}
            if row['state'] != 'reconciliation_required':
                raise HTTPException(409, 'Only uncertain submissions can be reconciled')
            if db.execute('SELECT 1 FROM generation_shots WHERE provider_job_id=? AND id<>?', (body.provider_job_id, shot_id)).fetchone():
                raise HTTPException(409, 'That provider job is already linked to another shot')
            content = json.loads(row['content'])
            result = invoke(['generate','get',body.provider_job_id])
            if not isinstance(result, dict) or result.get('id') != body.provider_job_id or result.get('job_type') != content['model']:
                raise HTTPException(409, 'The provider job ID or model does not match; review your provider history')
            db.execute("UPDATE generation_shots SET state='submitted',provider_job_id=?,result=? WHERE id=?",
                       (body.provider_job_id, json.dumps(result), shot_id))
        return {'id': shot_id, 'state': 'submitted', 'existing': False}

    @router.post('/generation/shots/{shot_id}/status')
    def status(shot_id: str):
        with connect() as db:
            row = db.execute('SELECT state,provider_job_id FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Shot not found')
        if row['state'] != 'submitted' or not row['provider_job_id']:
            raise HTTPException(409, 'A submitted provider job ID is required')
        result = invoke(['generate','get',row['provider_job_id']])
        with connect() as db:
            db.execute('UPDATE generation_shots SET result=? WHERE id=?', (json.dumps(result), shot_id))
        return {'id': shot_id, 'provider_job_id': row['provider_job_id'], 'result': result}
    @router.post('/generation/shots/{shot_id}/download')
    def download(shot_id: str):
        # Serializing downloads avoids double imports when a workflow is resumed twice.
        with download_lock:
            with connect() as db:
                asset = db.execute('SELECT media_id FROM generation_assets WHERE shot_id=?', (shot_id,)).fetchone()
                row = db.execute('SELECT state,result,provider_job_id FROM generation_shots WHERE id=?', (shot_id,)).fetchone()
            if asset:
                return {'id': shot_id, 'media_id': asset['media_id'], 'existing': True}
            if not row:
                raise HTTPException(404, 'Shot not found')
            result = json.loads(row['result']) if row['result'] else None
            if row['state'] != 'submitted' or not isinstance(result, dict) or str(result.get('status', '')).lower() != 'completed':
                raise HTTPException(409, 'The provider must report a completed shot first')
            if result.get('id') and result['id'] != row['provider_job_id']:
                raise HTTPException(409, 'Provider response does not match the submitted job')
            url = result.get('result_url')
            if not isinstance(url, str) or not url:
                raise HTTPException(422, 'The completed provider response has no video URL')
            temp_name = None
            try:
                with tempfile.NamedTemporaryFile(prefix='higgsfield-', suffix='.mp4', dir=inbox, delete=False) as temp:
                    temp_name = temp.name
                download_public_https(url, temp_name)
                import av
                with av.open(temp_name) as container:
                    if not container.streams.video:
                        raise ValueError('Provider output does not contain video')
                item = ingest(Path(temp_name).name)
                analyze(item['id'])
                with connect() as db:
                    db.execute('INSERT INTO generation_assets(shot_id,media_id) VALUES (?,?)', (shot_id, item['id']))
                return {'id': shot_id, 'media_id': item['id'], 'existing': False}
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(502, 'Could not retrieve or register the completed provider video') from exc
            finally:
                if temp_name:
                    Path(temp_name).unlink(missing_ok=True)

    return router
