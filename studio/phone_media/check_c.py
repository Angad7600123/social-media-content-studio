"""Exercise the isolated edit path with synthetic media through existing n8n."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
import imageio_ffmpeg
from .catalogue import Catalogue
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
                'mime': 'video/mp4'}], {'Selected'}, 'fixture-scan')
            staged = stage_original(original, checksum, phone / '.Temporary' / 'Transfers')
            catalogue.record_transfer(*scope, checksum, staged['path'])
            prepared = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'prepare', *scope], env=env, check=True, capture_output=True, text=True, timeout=180)
            media = json.loads(prepared.stdout)
            created = subprocess.run([sys.executable, '-B', '-m', 'studio.project_entry', 'create',
                '--request-id', 'phone-synthetic-project', '--title', 'Synthetic test',
                '--profile', 'personal'], env=env, check=True, capture_output=True, text=True, timeout=30)
            project = json.loads(created.stdout)
            edit_file = phone / 'synthetic-edit.json'
            edit_file.write_text(json.dumps({'request_id': 'synthetic-edit',
                'clips': [{'media_id': media['id'], 'start': 0, 'end': 1.5}],
                'transition': 'cut', 'source_audio_gain': 1.0}), encoding='utf-8')
            edit = subprocess.run([sys.executable, '-B', '-m', 'studio.project_entry',
                'edit', project['id'], str(edit_file)], env=env, check=True,
                capture_output=True, text=True, timeout=180)
            job = json.loads(edit.stdout)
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
            cleanup = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                'cleanup-staged', *scope], env=env, check=True, capture_output=True, text=True, timeout=30)
            assert json.loads(cleanup.stdout)['staging_removed']
            assert not Path(staged['path']).exists() and original.is_file()
            print('Check C passed with synthetic video through n8n; no export')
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
