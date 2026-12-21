"""Portable export of a finished studio edit and its referenced media."""
import json
import os
import tempfile
import threading
import uuid
import zipfile
from pathlib import Path
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

class HandoffRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    job_id: str

handoff_lock = threading.Lock()

def make_router(connect, projects):
    router = APIRouter()
    with connect() as db:
        db.execute('''CREATE TABLE IF NOT EXISTS edit_handoffs (
            id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL,
            job_id TEXT NOT NULL, path TEXT NOT NULL
        )''')

    @router.post('/handoffs')
    def create(body: HandoffRequest):
        with handoff_lock:
            with connect() as db:
                existing = db.execute('SELECT id,job_id,path FROM edit_handoffs WHERE request_id=?', (body.request_id,)).fetchone()
                if existing:
                    if existing['job_id'] != body.job_id:
                        raise HTTPException(409, 'Request ID already used for another edit')
                    if not Path(existing['path']).is_file():
                        raise HTTPException(409, 'The saved handoff file is missing; create a new handoff')
                    return {'id': existing['id'], 'existing': True}
                job = db.execute('SELECT state,output FROM jobs WHERE id=?', (body.job_id,)).fetchone()
                if not job:
                    raise HTTPException(404, 'Edit job not found')
                if job['state'] != 'completed':
                    raise HTTPException(409, 'An approved final export is required')
                folder = projects(body.job_id)
                edit_path = folder / 'edit-plan.json'
                timeline_path = folder / 'timeline.otio'
                if not edit_path.is_file() or not timeline_path.is_file() or not job['output'] or not Path(job['output']).is_file():
                    raise HTTPException(409, 'The edit files are incomplete')
                edit = json.loads(edit_path.read_text(encoding='utf-8'))
                ids = list(dict.fromkeys(clip['media_id'] for clip in edit['clips']))
                audio = edit.get('narration_media_id')
                if 'narration_media_id' not in edit:
                    assembly = db.execute('SELECT manifest FROM story_assemblies WHERE job_id=?', (body.job_id,)).fetchone()
                    if assembly:
                        audio = json.loads(assembly['manifest']).get('narration_media_id')
                if audio and audio not in ids:
                    ids.append(audio)
                media = []
                for media_id in ids:
                    row = db.execute('SELECT id,name,stored_path,sha256 FROM media WHERE id=?', (media_id,)).fetchone()
                    if not row or not Path(row['stored_path']).is_file():
                        raise HTTPException(409, 'A source media file is missing')
                    media.append(dict(row))
            import opentimelineio as otio
            timeline = otio.adapters.read_from_file(str(timeline_path))
            mapping = {Path(item['stored_path']).resolve().as_uri(): 'media/' + item['id'] + Path(item['stored_path']).suffix.lower() for item in media}
            for clip in timeline.find_clips():
                reference = clip.media_reference
                if hasattr(reference, 'target_url') and reference.target_url in mapping:
                    reference.target_url = mapping[reference.target_url]
            handoff_id = str(uuid.uuid4())
            handoff_path = folder / ('handoff-' + handoff_id + '.zip')
            temp_path = None
            timeline_temp = None
            try:
                with tempfile.NamedTemporaryFile(prefix='timeline-', suffix='.otio', dir=folder, delete=False) as temporary:
                    timeline_temp = Path(temporary.name)
                otio.adapters.write_to_file(timeline, str(timeline_temp))
                with tempfile.NamedTemporaryFile(prefix='handoff-', suffix='.tmp', dir=folder, delete=False) as temporary:
                    temp_path = Path(temporary.name)
                has_narration_track = any(track.name == 'Narration' for track in timeline.tracks)
                manifest = {'version': 1, 'job_id': body.job_id, 'state': job['state'],
                            'media': [{'id': m['id'], 'original_name': m['name'], 'sha256': m['sha256'], 'path': mapping[Path(m['stored_path']).resolve().as_uri()]} for m in media],
                            'notes': ['Timeline is OpenTimelineIO with relative media paths; compatibility varies by editor.',
                                      ('Original clip audio and narration are in the timeline; the narration source is also included.'
                                       if has_narration_track else
                                       'Original clip audio is in the timeline; supplied narration, if any, is included as a separate file.'),
                                      'Fades, captions and audio gain adjustments may need to be recreated; preview/final MP4 contains the rendered mix.']}
                with zipfile.ZipFile(temp_path, 'w', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                    archive.write(timeline_temp, 'timeline.otio')
                    archive.write(edit_path, 'edit-plan.json')
                    archive.write(job['output'], 'video/' + Path(job['output']).name)
                    for name in ('captions.srt', 'planned-narration.srt'):
                        path = folder / name
                        if path.is_file():
                            archive.write(path, name)
                    for item in media:
                        archive.write(item['stored_path'], mapping[Path(item['stored_path']).resolve().as_uri()])
                    archive.writestr('manifest.json', json.dumps(manifest, indent=2, ensure_ascii=False))
                os.replace(temp_path, handoff_path)
                temp_path = None
                with connect() as db:
                    db.execute('INSERT INTO edit_handoffs VALUES (?,?,?,?)', (handoff_id, body.request_id, body.job_id, str(handoff_path)))
            finally:
                if timeline_temp:
                    timeline_temp.unlink(missing_ok=True)
                if temp_path:
                    temp_path.unlink(missing_ok=True)
            return {'id': handoff_id, 'existing': False}

    @router.get('/handoffs')
    def list_handoffs():
        with connect() as db:
            rows = db.execute('SELECT id,job_id FROM edit_handoffs ORDER BY rowid DESC LIMIT 100').fetchall()
        return [dict(row) for row in rows]

    @router.get('/handoffs/{handoff_id}/file')
    def get_file(handoff_id: str):
        with connect() as db:
            row = db.execute('SELECT job_id,path FROM edit_handoffs WHERE id=?', (handoff_id,)).fetchone()
        if not row:
            raise HTTPException(404, 'Handoff not found')
        path = Path(row['path']).resolve()
        allowed_dir = Path(projects(row['job_id'])).resolve()
        if not path.is_relative_to(allowed_dir) or not path.is_file():
            raise HTTPException(404, 'Handoff file is unavailable')
        return FileResponse(path, filename=path.name, media_type='application/zip')
    return router
