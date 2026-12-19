"""Shared contracts for narrative decisions and visual observations.

These records describe review data. They do not invoke a model or mutate a story.
"""
import json
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator


class VisualObservation(BaseModel):
    asset_id: str = Field(min_length=1, max_length=128)
    asset_version: str = Field(min_length=1, max_length=128)
    shot_id: str = Field(min_length=1, max_length=128)
    timestamp_seconds: float = Field(ge=0, allow_inf_nan=False)
    observed: str = Field(min_length=1, max_length=3000)
    expected: str = Field(min_length=1, max_length=3000)
    mismatch: str = Field(default='', max_length=3000)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    severity: Literal['none', 'minor', 'blocking', 'uncertain']


class NarrativeProposal(BaseModel):
    story_revision: str = Field(min_length=1, max_length=128)
    observation_ids: list[str] = Field(min_length=1, max_length=100)
    action: Literal['accept', 'revise', 'regenerate', 'user_review']
    affected_beat_ids: list[str] = Field(default_factory=list, max_length=100)
    affected_shot_ids: list[str] = Field(default_factory=list, max_length=100)
    affected_line_ids: list[str] = Field(default_factory=list, max_length=100)
    changes_plot: bool = False
    changes_locked_script: bool = False
    rationale: str = Field(min_length=1, max_length=5000)

    @model_validator(mode='after')
    def require_scoped_changes(self):
        if self.action in ('revise', 'regenerate') and not (
            self.affected_beat_ids or self.affected_shot_ids or self.affected_line_ids
        ):
            raise ValueError('A change proposal must identify its affected items')
        return self

    @property
    def requires_user_approval(self):
        return self.changes_plot or self.changes_locked_script or self.action == 'user_review'


class ObservationBatch(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    project_version: int = Field(ge=1)
    observations: list[VisualObservation] = Field(min_length=1, max_length=100)


class ProposalRecord(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    project_version: int = Field(ge=1)
    proposal: NarrativeProposal


def make_router(connect, lock):
    router = APIRouter()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS visual_review_records (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, request_id TEXT NOT NULL,
            project_version INTEGER NOT NULL, kind TEXT NOT NULL, content TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(project_id, request_id)
        );
        ''')

    def save(project_id, body, kind):
        payload = body.model_dump_json()
        with lock, connect() as db:
            project = db.execute('SELECT version FROM creative_projects WHERE id=?', (project_id,)).fetchone()
            if not project:
                raise HTTPException(404, 'Project not found')
            existing = db.execute('SELECT id,kind,content FROM visual_review_records WHERE project_id=? AND request_id=?',
                                  (project_id, body.request_id)).fetchone()
            if existing:
                if existing['kind'] != kind or json.loads(existing['content']) != json.loads(payload):
                    raise HTTPException(409, 'Request ID already used for different review data')
                return {'id': existing['id'], 'existing': True}
            if project['version'] != body.project_version:
                raise HTTPException(409, 'Project changed; review the current version')
            if kind == 'proposal':
                for observation_id in body.proposal.observation_ids:
                    observation = db.execute('SELECT project_version FROM visual_review_records WHERE id=? AND project_id=? AND kind=?',
                                             (observation_id, project_id, 'observation_batch')).fetchone()
                    if not observation or observation['project_version'] != body.project_version:
                        raise HTTPException(422, 'Observations must belong to this project version')
            record_id = str(uuid.uuid4())
            db.execute('INSERT INTO visual_review_records(id,project_id,request_id,project_version,kind,content) VALUES (?,?,?,?,?,?)',
                       (record_id, project_id, body.request_id, body.project_version, kind, payload))
        return {'id': record_id, 'existing': False}

    @router.post('/projects/{project_id}/visual-observations')
    def observations(project_id: str, body: ObservationBatch):
        return save(project_id, body, 'observation_batch')

    @router.post('/projects/{project_id}/narrative-proposals')
    def proposal(project_id: str, body: ProposalRecord):
        return {**save(project_id, body, 'proposal'),
                'requires_user_approval': body.proposal.requires_user_approval,
                'notice': 'Proposal recorded only; no changes or generation were applied.'}

    @router.get('/projects/{project_id}/visual-reviews')
    def list_reviews(project_id: str):
        with connect() as db:
            if not db.execute('SELECT 1 FROM creative_projects WHERE id=?', (project_id,)).fetchone():
                raise HTTPException(404, 'Project not found')
            rows = db.execute('SELECT id,project_version,kind,content,created_at FROM visual_review_records WHERE project_id=? ORDER BY rowid',
                              (project_id,)).fetchall()
        return [{**dict(row), 'content': json.loads(row['content'])} for row in rows]

    return router
