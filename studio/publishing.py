"""Prepare local publishing reviews without making external requests."""
import hashlib
import json
import uuid
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

class PublishDraft(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    job_id: str
    platform: Literal['instagram', 'youtube']
    title: str = Field(min_length=1, max_length=100)
    caption: str = Field(default='', max_length=2200)

class PublishReview(BaseModel):
    notes: str = Field(min_length=1, max_length=3000)

def digest_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()

def make_router(connect, lock, get_job):
    router = APIRouter()
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS publication_drafts (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, content TEXT NOT NULL,
            file_hash TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending_review', notes TEXT
        )''')
    @router.post('/publishing/drafts')
    def create(body: PublishDraft):
        payload = body.model_dump_json()
        with lock, connect() as db:
            existing = db.execute('SELECT id,content FROM publication_drafts WHERE request_id=?', (body.request_id,)).fetchone()
            if existing:
                if json.loads(existing['content']) != json.loads(payload):
                    raise HTTPException(409, 'Request ID already used for different content')
                return {'id': existing['id'], 'existing': True}
            job = get_job(body.job_id)
            if job['state'] != 'completed' or not job['output'] or not Path(job['output']).is_file():
                raise HTTPException(409, 'A completed final export is required')
            sha256 = digest_file(job['output'])
            draft_id = str(uuid.uuid4())
            db.execute('INSERT INTO publication_drafts(id,request_id,content,file_hash) VALUES (?,?,?,?)',
                       (draft_id, body.request_id, payload, sha256))
        return {'id': draft_id, 'existing': False}

    @router.get('/publishing/drafts')
    def list_drafts():
        with connect() as db:
            rows = db.execute('SELECT id,content,status FROM publication_drafts ORDER BY rowid DESC').fetchall()
        return [{'id': row['id'], 'platform': json.loads(row['content'])['platform'],
                 'title': json.loads(row['content'])['title'], 'status': row['status']} for row in rows]

    @router.get('/publishing/drafts/{draft_id}')
    def get(draft_id: str):
        with connect() as db:
            row = db.execute('SELECT id,content,file_hash,status,notes FROM publication_drafts WHERE id=?', (draft_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Publishing draft not found')
        return {'id': row['id'], 'content': json.loads(row['content']), 'file_sha256': row['file_hash'],
                'status': row['status'], 'review_notes': row['notes'],
                'notice': 'This is a local preparation record. No account is connected and nothing is published.'}

    @router.post('/publishing/drafts/{draft_id}/approve')
    def approve(draft_id: str, body: PublishReview):
        with lock, connect() as db:
            row = db.execute('SELECT content,file_hash,status,notes FROM publication_drafts WHERE id=?', (draft_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Publishing draft not found')
            if row['status'] == 'reviewed':
                if row['notes'] == body.notes:
                    return {'id': draft_id, 'status': 'reviewed', 'existing': True}
                raise HTTPException(409, 'Draft already reviewed; create a new draft for changes')
            job = get_job(json.loads(row['content'])['job_id'])
            if job['state'] != 'completed' or not job['output'] or not Path(job['output']).is_file() or digest_file(job['output']) != row['file_hash']:
                raise HTTPException(409, 'The exported file changed or is unavailable; prepare a new draft')
            db.execute("UPDATE publication_drafts SET status='reviewed',notes=? WHERE id=?", (body.notes, draft_id))
        return {'id': draft_id, 'status': 'reviewed', 'existing': False, 'published': False}
    return router
