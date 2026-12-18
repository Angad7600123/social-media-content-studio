"""A local, human-reviewed source and claim record for business explainers."""
import json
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


def make_router(connect, lock):
    router = APIRouter()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS business_dossiers (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, content TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending_review', review_notes TEXT
        );
        ''')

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
    return router
