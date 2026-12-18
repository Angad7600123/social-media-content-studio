"""Read-only snapshots of explicitly selected Notion page blocks."""
import json
import uuid
from typing import Any
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

class NotionSnapshot(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    page_id: str = Field(min_length=1, max_length=100)
    blocks: list[dict[str, Any]] = Field(max_length=2000)

    @field_validator('blocks')
    @classmethod
    def size_limit(cls, value):
        if len(json.dumps(value, ensure_ascii=False).encode('utf-8')) > 4 * 1024 * 1024:
            raise ValueError('Notion page snapshot exceeds 4 MB')
        return value


def make_router(connect, lock):
    router = APIRouter()
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS notion_snapshots (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, page_id TEXT NOT NULL,
            content TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )''')

    @router.post('/notion/snapshots')
    def save(body: NotionSnapshot):
        data = json.dumps(body.blocks, ensure_ascii=False)
        with lock, connect() as db:
            previous = db.execute('SELECT id,page_id,content FROM notion_snapshots WHERE request_id=?', (body.request_id,)).fetchone()
            if previous:
                if previous['page_id'] != body.page_id or json.loads(previous['content']) != body.blocks:
                    raise HTTPException(409, 'Request ID already used for another snapshot')
                return {'id': previous['id'], 'existing': True}
            snapshot_id = str(uuid.uuid4())
            db.execute('INSERT INTO notion_snapshots(id,request_id,page_id,content) VALUES (?,?,?,?)',
                       (snapshot_id, body.request_id, body.page_id, data))
        return {'id': snapshot_id, 'existing': False}

    @router.get('/notion/snapshots/{snapshot_id}')
    def get(snapshot_id: str):
        with connect() as db:
            row = db.execute('SELECT id,page_id,content,created_at FROM notion_snapshots WHERE id=?', (snapshot_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Notion snapshot not found')
        return {'id': row['id'], 'page_id': row['page_id'], 'blocks': json.loads(row['content']),
                'created_at': row['created_at'], 'scope': 'Top-level blocks only; child pages and nested blocks are not included.'}
    return router
