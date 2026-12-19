"""Exercise the isolated edit path with synthetic media through existing n8n."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import re
import sqlite3
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import imageio_ffmpeg
import cv2
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from .catalogue import Catalogue
from .dashboard import make_router
from .transfer import stage_original


def call(method, url, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = Request(url, data=data, method=method, headers={'Content-Type': 'application/json'})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def run():
    with tempfile.TemporaryDirectory(prefix='phone-private-test-') as temp:
        root = Path(temp)
        phone = root / 'Phone Media'
        env = os.environ.copy()
        env['PHONE_MEDIA_CONTENT_ROOT'] = str(root)
        env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
        database = phone / 'Metadata' / 'PrivateStudio' / 'studio.sqlite'
        database.parent.mkdir(parents=True)
        db = sqlite3.connect(database)
        db.execute('''CREATE TABLE jobs (id TEXT PRIMARY KEY,request_id TEXT UNIQUE NOT NULL,
            state TEXT NOT NULL,request TEXT NOT NULL,output TEXT,error TEXT)''')
        db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?)', ('fixture-blocked', 'blocked',
            'planning', json.dumps({'media_ids': ['fixture'], 'controller': 'codex'}), None, None))
        db.commit()
        db.close()
        process = subprocess.Popen([sys.executable, '-B', '-m', 'uvicorn',
            'studio.phone_media.private_worker:app', '--host', '127.0.0.1', '--port', '8767'],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(50):
                if process.poll() is not None:
                    raise RuntimeError('Private worker did not start')
                try:
                    call('GET', 'http://127.0.0.1:8767/health')
                    break
                except (OSError, URLError):
                    time.sleep(0.2)
            else:
                raise RuntimeError('Private worker did not become ready')
            for _ in range(50):
                blocked = call('GET', 'http://127.0.0.1:8767/jobs/fixture-blocked')
                if blocked['state'] == 'failed':
                    break
                time.sleep(0.1)
            assert blocked['state'] == 'failed' and 'Only private editing jobs' in blocked['error']
            for path in ('/generation/shots', '/creative-plan'):
                try:
                    call('POST', 'http://127.0.0.1:8767' + path, {})
                    raise AssertionError('Cloud route was available')
                except HTTPError as exc:
                    assert exc.code == 403
            try:
                call('POST', 'http://127.0.0.1:8767/projects',
                     {'request_id': 'fixture-denied', 'title': 'Test', 'profile': 'entertainment'})
                raise AssertionError('Entertainment project was accepted')
            except HTTPError as exc:
                assert exc.code == 403
            original = root / 'fixture.mp4'
            subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-y', '-f', 'lavfi',
                '-i', 'color=c=blue:s=320x568:r=24:d=2', '-pix_fmt', 'yuv420p',
                '-c:v', 'libx264', str(original)], check=True, capture_output=True, timeout=60)
            checksum = hashlib.sha256(original.read_bytes()).hexdigest()
            catalogue = Catalogue(phone / 'Metadata' / 'catalogue.sqlite')
            scope = ('fixture', 'test', 'video', '1')
            catalogue.ingest(scope[0], scope[1], [{'id': scope[2], 'revision': scope[3],
                'name': 'fixture.mp4', 'folder': 'Selected', 'size': original.stat().st_size,
                'mime': 'video/mp4'}, {'id': 'photo-a', 'revision': '1', 'name': 'photo-a.jpg',
                'folder': 'Selected', 'size': 100, 'mime': 'image/jpeg'},
                {'id': 'photo-b', 'revision': '1', 'name': 'photo-b.jpg',
                'folder': 'Selected', 'size': 100, 'mime': 'image/jpeg'}], {'Selected'}, 'fixture-scan')
            cache = phone / '.Temporary' / 'Previews'
            cache.mkdir(parents=True)
            for n, shade in [('photo-a', 70), ('photo-b', 150)]:
                path = cache / (hashlib.sha256(n.encode()).hexdigest() + '.jpg')
                assert cv2.imwrite(str(path), np.full((80, 60, 3), shade, dtype=np.uint8))
                catalogue.add_frame('fixture', 'test', n, '1', 0, path)
            photo_source = root / 'selected-photo.jpg'
            assert cv2.imwrite(str(photo_source), np.full((80, 60, 3), 70, dtype=np.uint8))
            photo_hash = hashlib.sha256(photo_source.read_bytes()).hexdigest()
            photo_scope = ('fixture', 'test', 'photo-a', '1')
            photo_stage = stage_original(photo_source, photo_hash, phone / '.Temporary' / 'Transfers')
            catalogue.record_transfer(*photo_scope, photo_hash, photo_stage['path'])
            photo_result = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'prepare', *photo_scope], env=env, check=True, capture_output=True, text=True, timeout=30)
            assert json.loads(photo_result.stdout)['kind'] == 'photo'
            dashboard = FastAPI()
            dashboard.include_router(make_router(root))
            with TestClient(dashboard) as client:
                assert 'photo-a.jpg' in client.get('/phone-media').text
                assert 'photo-b.jpg' in client.get('/phone-media/candidates').text
                response = client.get('/phone-media/photo', params={
                    'device': 'fixture', 'volume': 'test', 'media_id': 'photo-a', 'revision': '1'})
                assert response.status_code == 200 and response.content == photo_source.read_bytes()
            if env.get('PHONE_MEDIA_CHECK_MODEL') == '1':
                from .analysis import describe_preview
                preview = cache / (hashlib.sha256(b'photo-a').hexdigest() + '.jpg')
                result = describe_preview(preview, cache)
                assert result['description']
                print('Local vision model returned a synthetic-frame description', flush=True)
            subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'cleanup-staged', *photo_scope], env=env, check=True, capture_output=True, text=True, timeout=30)
            assert not Path(photo_stage['path']).exists() and photo_source.exists()
            staged = stage_original(original, checksum, phone / '.Temporary' / 'Transfers')
            catalogue.record_transfer(*scope, checksum, staged['path'])
            prepared = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'prepare', *scope], env=env, check=True, capture_output=True, text=True, timeout=180)
            media = json.loads(prepared.stdout)
            detected = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'scenes', *scope], env=env, check=True, capture_output=True, text=True, timeout=90)
            assert isinstance(json.loads(detected.stdout)['scenes'], int)
            with TestClient(dashboard) as client:
                page = client.get('/phone-media')
                token = re.search(r"const token='([^']+)'", page.text).group(1)
                headers = {'Origin': 'http://127.0.0.1:8765', 'X-Phone-Token': token}
                created = client.post('/phone-media/editor/project', headers=headers,
                    json={'title': 'Synthetic test', 'profile': 'personal', 'brief': 'Synthetic fixture'})
                assert created.status_code == 200, created.text
                project = created.json()
                response = client.post('/phone-media/editor/timeline', headers={
                    'Origin': 'http://127.0.0.1:8765', 'X-Phone-Token': token},
                    json={'project_id': project['id'], 'transition': 'cut', 'clips': [
                        {'device': scope[0], 'volume': scope[1], 'media_id': scope[2],
                         'revision': scope[3], 'start': 0, 'end': 0.75},
                        {'device': scope[0], 'volume': scope[1], 'media_id': scope[2],
                         'revision': scope[3], 'start': 0.75, 'end': 1.5}]})
                assert response.status_code == 200, response.text
                job = response.json()
            for _ in range(120):
                state = call('GET', 'http://127.0.0.1:8767/jobs/' + job['id'])
                if state['state'] in ('needs_review', 'failed'):
                    break
                time.sleep(1)
            if state['state'] != 'needs_review':
                raise RuntimeError('Synthetic preview did not complete: ' + str(state.get('error')))
            output = Path(state['output'])
            assert output.is_file() and state.get('preview_sha256')
            probe = subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), '-v', 'error', '-i',
                                    str(output), '-f', 'null', '-'], capture_output=True, timeout=60)
            assert probe.returncode == 0
            assert original.read_bytes() and digest_file(output) == state['preview_sha256']
            original_preview_hash = state['preview_sha256']
            with TestClient(dashboard) as client:
                page = client.get('/phone-media')
                token = re.search(r"const token='([^']+)'", page.text).group(1)
                revision = client.post('/phone-media/editor/timeline', headers={
                    'Origin': 'http://127.0.0.1:8765', 'X-Phone-Token': token},
                    json={'project_id': project['id'], 'transition': 'cut',
                          'revise_job_id': job['id'], 'clips': [{
                              'device': scope[0], 'volume': scope[1], 'media_id': scope[2],
                              'revision': scope[3], 'start': 0.25, 'end': 1.25}]})
                assert revision.status_code == 200, revision.text
                revision_id = revision.json()['id']
            for _ in range(120):
                revised = call('GET', 'http://127.0.0.1:8767/jobs/' + revision_id)
                if revised['state'] in ('needs_review', 'failed'):
                    break
                time.sleep(1)
            assert revised['state'] == 'needs_review'
            assert digest_file(output) == original_preview_hash
            # Simulate a persisted in-progress edit, then restart the isolated worker.
            db = sqlite3.connect(database)
            db.execute("UPDATE jobs SET state='editing' WHERE id=?", (revision_id,))
            db.commit()
            db.close()
            process.terminate()
            process.wait(timeout=10)
            process = subprocess.Popen([sys.executable, '-B', '-m', 'uvicorn',
                'studio.phone_media.private_worker:app', '--host', '127.0.0.1', '--port', '8767'],
                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            recovered = None
            for _ in range(120):
                if process.poll() is not None:
                    raise RuntimeError('Private worker did not restart')
                try:
                    recovered = call('GET', 'http://127.0.0.1:8767/jobs/' + revision_id)
                    if recovered['state'] in ('needs_review', 'failed'):
                        break
                except (OSError, URLError):
                    pass
                time.sleep(1)
            assert recovered and recovered['state'] == 'needs_review'
            assert digest_file(output) == original_preview_hash
            cleanup = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'cleanup-staged', *scope], env=env, check=True, capture_output=True, text=True, timeout=30)
            assert json.loads(cleanup.stdout)['staging_removed']
            assert not Path(staged['path']).exists() and original.is_file()
            print('Check C passed with synthetic photo and n8n video preview; no export')
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def digest_file(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


if __name__ == '__main__':
    run()
