"""Immutable project story snapshots and explicitly approved scoped patches."""
import hashlib
import json
import uuid
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, model_validator


class StoryItem(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    text: str = Field(max_length=12000)
    locked: bool = False
    dependencies: list[str] = Field(default_factory=list, max_length=100)


class StorySnapshot(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    project_version: int = Field(ge=1)
    beats: list[StoryItem] = Field(default_factory=list, max_length=100)
    shots: list[StoryItem] = Field(default_factory=list, max_length=100)
    lines: list[StoryItem] = Field(default_factory=list, max_length=100)

    @model_validator(mode='after')
    def unique_ids(self):
        ids = [item.id for items in (self.beats, self.shots, self.lines) for item in items]
        if len(ids) != len(set(ids)):
            raise ValueError('Story item IDs must be unique')
        if any(dep not in ids for items in (self.beats, self.shots, self.lines)
               for item in items for dep in item.dependencies):
            raise ValueError('Story dependencies must refer to known item IDs')
        return self


class PatchItem(BaseModel):
    id: str = Field(min_length=1, max_length=128)
    text: str = Field(max_length=12000)


class StoryPatch(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    parent_revision: str = Field(min_length=1, max_length=128)
    proposal_id: str = Field(min_length=1, max_length=128)
    changes: list[PatchItem] = Field(min_length=1, max_length=100)


class PatchDecision(BaseModel):
    decision: Literal['approved', 'rejected']
    notes: str = Field(default='', max_length=5000)
    patch: StoryPatch | None = None

    @model_validator(mode='after')
    def require_patch_for_approval(self):
        if self.decision == 'approved' and self.patch is None:
            raise ValueError('Approval must include the exact patch being reviewed')
        if self.decision == 'rejected' and self.patch is not None:
            raise ValueError('A rejection does not take a patch')
        return self


def patch_fingerprint(project_id: str, patch: StoryPatch):
    value = {'project_id': project_id, **patch.model_dump(exclude={'request_id'})}
    encoded = json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def make_router(connect, lock):
    router = APIRouter()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS story_revision_records (
            id TEXT PRIMARY KEY, project_id TEXT NOT NULL, request_id TEXT NOT NULL,
            parent_id TEXT, content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(project_id, request_id)
        );
        CREATE TABLE IF NOT EXISTS story_patch_decisions (
            proposal_id TEXT PRIMARY KEY, decision TEXT NOT NULL, notes TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS story_patch_requests (
            project_id TEXT NOT NULL, request_id TEXT NOT NULL, input TEXT NOT NULL,
            revision_id TEXT NOT NULL, PRIMARY KEY(project_id, request_id)
        );
        CREATE TABLE IF NOT EXISTS story_patch_authorizations (
            proposal_id TEXT PRIMARY KEY, patch_sha256 TEXT NOT NULL
        );
        ''')

    @router.post('/projects/{project_id}/story-revisions')
    def create(project_id: str, body: StorySnapshot):
        payload = body.model_dump_json()
        with lock, connect() as db:
            project = db.execute('SELECT version FROM creative_projects WHERE id=?', (project_id,)).fetchone()
            if not project:
                raise HTTPException(404, 'Project not found')
            existing = db.execute('SELECT id,content FROM story_revision_records WHERE project_id=? AND request_id=?',
                                  (project_id, body.request_id)).fetchone()
            if existing:
                if json.loads(existing['content']) != json.loads(payload):
                    raise HTTPException(409, 'Request ID already used for different story content')
                return {'id': existing['id'], 'existing': True}
            if project['version'] != body.project_version:
                raise HTTPException(409, 'Project changed; reload before saving')
            if db.execute('SELECT 1 FROM story_revision_records WHERE project_id=?', (project_id,)).fetchone():
                raise HTTPException(409, 'Use a scoped patch for an existing story')
            revision = str(uuid.uuid4())
            db.execute('INSERT INTO story_revision_records(id,project_id,request_id,content) VALUES (?,?,?,?)',
                       (revision, project_id, body.request_id, payload))
        return {'id': revision, 'existing': False}

    @router.get('/projects/{project_id}/story-revisions/{revision_id}')
    def get(project_id: str, revision_id: str):
        with connect() as db:
            row = db.execute('SELECT id,parent_id,content FROM story_revision_records WHERE id=? AND project_id=?',
                             (revision_id, project_id)).fetchone()
        if not row:
            raise HTTPException(404, 'Story revision not found')
        return {'id': row['id'], 'parent_id': row['parent_id'], 'story': json.loads(row['content'])}

    @router.post('/projects/{project_id}/narrative-proposals/{proposal_id}/decision')
    def decide(project_id: str, proposal_id: str, body: PatchDecision):
        with lock, connect() as db:
            proposal = db.execute('SELECT content FROM visual_review_records WHERE id=? AND project_id=? AND kind=?',
                                  (proposal_id, project_id, 'proposal')).fetchone()
            if not proposal:
                raise HTTPException(404, 'Proposal not found')
            fingerprint = None
            if body.patch:
                contents = json.loads(proposal['content'])['proposal']
                if body.patch.proposal_id != proposal_id or body.patch.parent_revision != contents['story_revision']:
                    raise HTTPException(422, 'Patch must match the proposal and story revision')
                allowed = set(contents['affected_beat_ids'] + contents['affected_shot_ids'] + contents['affected_line_ids'])
                changes = [change.id for change in body.patch.changes]
                if len(changes) != len(set(changes)) or any(item not in allowed for item in changes):
                    raise HTTPException(422, 'Patch changes must be unique and within the proposal scope')
                fingerprint = patch_fingerprint(project_id, body.patch)
            prior = db.execute('SELECT decision,notes FROM story_patch_decisions WHERE proposal_id=?', (proposal_id,)).fetchone()
            if prior:
                authorization = db.execute('SELECT patch_sha256 FROM story_patch_authorizations WHERE proposal_id=?', (proposal_id,)).fetchone()
                saved_fingerprint = authorization['patch_sha256'] if authorization else None
                if prior['decision'] != body.decision or prior['notes'] != body.notes or fingerprint != saved_fingerprint:
                    raise HTTPException(409, 'Proposal already has a decision')
                return {'proposal_id': proposal_id, 'existing': True}
            db.execute('INSERT INTO story_patch_decisions(proposal_id,decision,notes) VALUES (?,?,?)',
                       (proposal_id, body.decision, body.notes))
            if fingerprint:
                db.execute('INSERT INTO story_patch_authorizations(proposal_id,patch_sha256) VALUES (?,?)',
                           (proposal_id, fingerprint))
        return {'proposal_id': proposal_id, 'existing': False}

    @router.post('/projects/{project_id}/story-patches')
    def patch(project_id: str, body: StoryPatch):
        with lock, connect() as db:
            previous = db.execute('SELECT revision_id,input FROM story_patch_requests WHERE project_id=? AND request_id=?',
                                  (project_id, body.request_id)).fetchone()
            if previous:
                if json.loads(previous['input']) != body.model_dump():
                    raise HTTPException(409, 'Request ID already used for a different patch')
                return {'id': previous['revision_id'], 'parent_id': body.parent_revision, 'existing': True}
            parent = db.execute('SELECT content FROM story_revision_records WHERE id=? AND project_id=?',
                                (body.parent_revision, project_id)).fetchone()
            record = db.execute('SELECT content,project_version FROM visual_review_records WHERE id=? AND project_id=? AND kind=?',
                                (body.proposal_id, project_id, 'proposal')).fetchone()
            if not parent or not record:
                raise HTTPException(404, 'Story revision or proposal not found')
            proposal = json.loads(record['content'])['proposal']
            if proposal['story_revision'] != body.parent_revision or proposal['action'] != 'revise':
                raise HTTPException(409, 'Proposal does not authorize a revision of this story')
            story = json.loads(parent['content'])
            current_project = db.execute('SELECT version FROM creative_projects WHERE id=?', (project_id,)).fetchone()
            if not current_project or current_project['version'] != record['project_version'] or story['project_version'] != record['project_version']:
                raise HTTPException(409, 'Project or story changed since the review')
            permitted = set(proposal['affected_beat_ids'] + proposal['affected_shot_ids'] + proposal['affected_line_ids'])
            items = {item['id']: item for section in ('beats', 'shots', 'lines') for item in story[section]}
            ids = [change.id for change in body.changes]
            if len(ids) != len(set(ids)) or any(i not in items or i not in permitted for i in ids):
                raise HTTPException(422, 'Changes must name unique items within the proposed scope')
            beat_ids = {item['id'] for item in story['beats']}
            needs_approval = (proposal['changes_plot'] or proposal['changes_locked_script']
                              or any(items[i]['locked'] or i in beat_ids for i in ids))
            decision = db.execute('SELECT decision FROM story_patch_decisions WHERE proposal_id=?', (body.proposal_id,)).fetchone()
            if decision and decision['decision'] == 'rejected':
                raise HTTPException(409, 'The proposal was rejected')
            if needs_approval and (not decision or decision['decision'] != 'approved'):
                raise HTTPException(409, 'Approve the proposal before changing locked story material')
            if needs_approval:
                authorization = db.execute('SELECT patch_sha256 FROM story_patch_authorizations WHERE proposal_id=?',
                                           (body.proposal_id,)).fetchone()
                if not authorization or authorization['patch_sha256'] != patch_fingerprint(project_id, body):
                    raise HTTPException(409, 'Approve this exact patch before changing locked story material')
            for change in body.changes:
                items[change.id]['text'] = change.text
            revision_id = str(uuid.uuid4())
            story['request_id'] = body.request_id
            db.execute('INSERT INTO story_revision_records(id,project_id,request_id,parent_id,content) VALUES (?,?,?,?,?)',
                       (revision_id, project_id, body.request_id, body.parent_revision, json.dumps(story)))
            db.execute('INSERT INTO story_patch_requests(project_id,request_id,input,revision_id) VALUES (?,?,?,?)',
                       (project_id, body.request_id, body.model_dump_json(), revision_id))
        return {'id': revision_id, 'parent_id': body.parent_revision, 'existing': False}

    return router
