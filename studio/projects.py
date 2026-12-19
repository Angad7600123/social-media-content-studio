"""Persistent creative projects and their shared editing jobs."""
import json
import uuid
import http.client
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=200)
    profile: Literal['personal', 'business', 'entertainment']
    brief: str = Field(default='', max_length=20000)


class ProjectUpdate(BaseModel):
    brief: str = Field(max_length=20000)
    references: list[str] = Field(default_factory=list, max_length=100)
    decisions: list[str] = Field(default_factory=list, max_length=200)
    tasks: list[str] = Field(default_factory=list, max_length=200)
    next_action: str = Field(default='', max_length=2000)
    expected_version: int = Field(ge=1)


def make_router(connect, lock, edit_model, create_job):
    router = APIRouter()
    with connect() as db:
        db.executescript('''
        CREATE TABLE IF NOT EXISTS creative_projects (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
            initial_content TEXT NOT NULL, content TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS creative_project_jobs (
            project_id TEXT NOT NULL, job_id TEXT NOT NULL UNIQUE,
            PRIMARY KEY (project_id, job_id)
        );
        ''')

    @router.post('/projects')
    def create(body: ProjectCreate):
        initial = body.model_dump_json()
        with lock, connect() as db:
            row = db.execute('SELECT id,initial_content FROM creative_projects WHERE request_id=?', (body.request_id,)).fetchone()
            if row:
                if json.loads(row['initial_content']) != json.loads(initial):
                    raise HTTPException(409, 'Request ID already used for a different project')
                return {'id': row['id'], 'existing': True}
            project_id = str(uuid.uuid4())
            content = {'title': body.title, 'profile': body.profile, 'brief': body.brief,
                       'references': [], 'decisions': [], 'tasks': [], 'next_action': ''}
            db.execute('INSERT INTO creative_projects(id,request_id,initial_content,content) VALUES (?,?,?,?)',
                       (project_id, body.request_id, initial, json.dumps(content)))
        return {'id': project_id, 'existing': False}

    @router.get('/projects')
    def list_projects():
        with connect() as db:
            rows = db.execute('SELECT id,content,version,updated_at FROM creative_projects ORDER BY updated_at DESC, rowid DESC').fetchall()
        return [{'id': row['id'], **json.loads(row['content']), 'version': row['version'],
                 'updated_at': row['updated_at']} for row in rows]

    @router.get('/projects/{project_id}')
    def get(project_id: str):
        with connect() as db:
            row = db.execute('SELECT * FROM creative_projects WHERE id=?', (project_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Project not found')
            jobs = db.execute('SELECT jobs.id,jobs.state,jobs.output,jobs.error FROM creative_project_jobs '
                              'JOIN jobs ON jobs.id=creative_project_jobs.job_id WHERE project_id=? '
                              'ORDER BY creative_project_jobs.rowid DESC', (project_id,)).fetchall()
        return {'id': row['id'], **json.loads(row['content']), 'version': row['version'],
                'created_at': row['created_at'], 'updated_at': row['updated_at'],
                'jobs': [dict(job) for job in jobs]}

    @router.put('/projects/{project_id}')
    def update(project_id: str, body: ProjectUpdate):
        with lock, connect() as db:
            row = db.execute('SELECT content,version FROM creative_projects WHERE id=?', (project_id,)).fetchone()
            if not row:
                raise HTTPException(404, 'Project not found')
            if row['version'] != body.expected_version:
                raise HTTPException(409, 'Project changed; reload it before saving')
            content = json.loads(row['content'])
            content.update(body.model_dump(exclude={'expected_version'}))
            db.execute('UPDATE creative_projects SET content=?,version=version+1,updated_at=CURRENT_TIMESTAMP WHERE id=?',
                       (json.dumps(content), project_id))
        return {'id': project_id, 'version': body.expected_version + 1}

    @router.post('/projects/{project_id}/edits')
    def start_edit(project_id: str, body: edit_model, tasks: BackgroundTasks):
        if project_id.startswith('phone-private-'):
            identifier = project_id.removeprefix('phone-private-')
            try:
                if str(uuid.UUID(identifier)) != identifier:
                    raise ValueError('Invalid private project')
            except ValueError as exc:
                raise HTTPException(400, 'Invalid private project') from exc
            if body.revision_notes:
                raise HTTPException(400, 'Private edit notes must not be sent through n8n')
            connection = http.client.HTTPConnection('127.0.0.1', 8767, timeout=130)
            try:
                connection.request('POST', '/projects/' + identifier + '/edits',
                                   body.model_dump_json().encode('utf-8'),
                                   {'Content-Type': 'application/json'})
                response = connection.getresponse()
                payload = response.read(65536)
                if response.status != 200:
                    raise HTTPException(response.status, 'Private phone edit was not accepted')
                return json.loads(payload)
            except (OSError, ValueError) as exc:
                raise HTTPException(503, 'Private phone studio is unavailable') from exc
            finally:
                connection.close()
        with connect() as db:
            if not db.execute('SELECT 1 FROM creative_projects WHERE id=?', (project_id,)).fetchone():
                raise HTTPException(404, 'Project not found')
        # Namespace the request ID so each project can use its own stable IDs.
        import hashlib
        request_id = 'project-' + hashlib.sha256((project_id + ':' + body.request_id).encode()).hexdigest()
        edit = body.model_copy(update={'request_id': request_id})
        result = create_job(edit, tasks)
        with lock, connect() as db:
            db.execute('INSERT OR IGNORE INTO creative_project_jobs(project_id,job_id) VALUES (?,?)',
                       (project_id, result['id']))
        return {**result, 'project_id': project_id}

    return router
