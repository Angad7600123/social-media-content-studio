"""Exercise one local TLS session with synthetic data and no phone access."""
import hashlib
import base64
import http.client
import json
import re
import ssl
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path
import cv2
import numpy as np
from fastapi import FastAPI
from fastapi.testclient import TestClient
from .catalogue import Catalogue
from .dashboard import make_router
from .receiver_autostart import save_settings, settings_path


def run():
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        bundle = root / 'fixture.zip'
        manifest = {'device': 'fixture', 'volume': 'test', 'scan_id': 'one',
                    'items': [{'id': 'one', 'revision': '1', 'folder': 'Selected',
                               'name': 'test.jpg', 'size': 10, 'captured': None, 'frames': []}]}
        with zipfile.ZipFile(bundle, 'w') as archive:
            archive.writestr('manifest.json', json.dumps(manifest))
        process = subprocess.Popen([sys.executable, '-B', '-m', 'studio.phone_media.receiver',
                                    '--address', '127.0.0.1', '--port', '0', '--content-root', temp],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            address = process.stdout.readline().strip()
            if not address.startswith('Address: '):
                raise RuntimeError(process.stderr.read())
            fingerprint = process.stdout.readline().strip().split(': ', 1)[1]
            code = process.stdout.readline().strip().split(': ', 1)[1]
            port = int(re.search(r':(\d+)$', address).group(1))
            context = ssl._create_unverified_context()
            def send(token):
                connection = http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=10)
                connection.connect()
                assert hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest() == fingerprint
                connection.request('POST', '/preview-bundle', body=bundle.read_bytes(), headers={
                    'Content-Type': 'application/zip', 'X-Phone-Code': token})
                response = connection.getresponse()
                status = response.status
                response.read()
                connection.close()
                return status
            assert send('wrong') == 403
            assert send(code) == 200
            process.wait(timeout=10)
            assert process.returncode == 0
            catalogue = Catalogue(root / 'Phone Media' / 'Metadata' / 'catalogue.sqlite')
            data = b'synthetic original'
            catalogue.ingest('fixture', 'test', [{'id': 'asset', 'revision': '1',
                'folder': 'Selected', 'name': 'synthetic.mp4', 'size': len(data),
                'mime': 'video/mp4'}], {'Selected'}, 'original-test')
            original = subprocess.Popen([sys.executable, '-B', '-m', 'studio.phone_media.receiver',
                '--address', '127.0.0.1', '--port', '0', '--content-root', temp,
                '--original-device', 'fixture', '--original-volume', 'test',
                '--original-id', 'asset', '--original-revision', '1'],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                url = original.stdout.readline().strip()
                if not url.startswith('Address: '):
                    raise RuntimeError(original.stderr.read())
                original_fingerprint = original.stdout.readline().strip().split(': ', 1)[1]
                original_code = original.stdout.readline().strip().split(': ', 1)[1]
                original_port = int(re.search(r':(\d+)$', url).group(1))
                interrupted = http.client.HTTPSConnection('127.0.0.1', original_port, context=context, timeout=10)
                interrupted.putrequest('POST', '/original')
                for header, value in {'Content-Length': str(len(data)), 'X-Phone-Code': original_code,
                    'X-Device': 'fixture', 'X-Volume': 'test', 'X-Media-Id': 'asset',
                    'X-Revision': '1', 'X-Original-SHA256': hashlib.sha256(data).hexdigest()}.items():
                    interrupted.putheader(header, value)
                interrupted.endheaders()
                interrupted.send(data[:3])
                interrupted.close()
                wrong = http.client.HTTPSConnection('127.0.0.1', original_port, context=context, timeout=10)
                wrong.request('POST', '/original', body=data, headers={
                    'X-Phone-Code': original_code, 'X-Device': 'fixture', 'X-Volume': 'test',
                    'X-Media-Id': 'asset', 'X-Revision': '1', 'X-Original-SHA256': '0' * 64})
                response = wrong.getresponse()
                assert response.status == 400
                response.read()
                wrong.close()
                staging = root / 'Phone Media' / '.Temporary' / 'Transfers'
                assert not list(staging.glob('*.partial'))
                connection = http.client.HTTPSConnection('127.0.0.1', original_port,
                                                        context=context, timeout=10)
                connection.connect()
                assert hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest() == original_fingerprint
                checksum = hashlib.sha256(data).hexdigest()
                connection.request('POST', '/original', body=data, headers={
                    'X-Phone-Code': original_code, 'X-Device': 'fixture', 'X-Volume': 'test',
                    'X-Media-Id': 'asset', 'X-Revision': '1', 'X-Original-SHA256': checksum})
                response = connection.getresponse()
                payload = json.loads(response.read())
                assert response.status == 200 and Path(payload['path']).read_bytes() == data
                connection.close()
                original.wait(timeout=10)
                assert original.returncode == 0
            finally:
                if original.poll() is None:
                    original.terminate()
                    original.wait(timeout=10)
            app = FastAPI()
            app.include_router(make_router(root))
            with TestClient(app) as client:
                page = client.get('/phone-media')
                token = re.search(r"const token='([^']+)'", page.text).group(1)
                headers = {'Origin': 'http://127.0.0.1:8765', 'X-Phone-Token': token}
                assert client.post('/phone-media/session',
                                   json={'address': '127.0.0.1', 'port': 0}).status_code == 403
                started = client.post('/phone-media/session', headers=headers,
                                      json={'address': '127.0.0.1', 'port': 0})
                assert started.status_code == 200 and len(started.json()['fingerprint']) == 64
                qr = started.json()['qr']
                assert qr and qr.startswith('data:image/png;base64,')
                image = cv2.imdecode(np.frombuffer(base64.b64decode(qr.split(',', 1)[1]),
                                                    dtype=np.uint8), cv2.IMREAD_GRAYSCALE)
                decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(image)
                assert decoded.startswith('phonemedia://pair?')
                assert client.post('/phone-media/session/stop', headers=headers).status_code == 200
                for _ in range(30):
                    if not list((root / 'Phone Media' / 'Metadata' / 'Connections').glob('*.signal')):
                        break
                    time.sleep(0.2)
                else:
                    raise AssertionError('Receiver did not stop')
                paired_ui = client.post('/phone-media/session', headers=headers,
                    json={'address': '127.0.0.1', 'port': 0, 'mode': 'paired'})
                assert paired_ui.status_code == 200 and len(paired_ui.json()['fingerprint']) == 64
                assert client.post('/phone-media/session/stop', headers=headers).status_code == 200
                for _ in range(50):
                    if not list((root / 'Phone Media' / 'Metadata' / 'Connections').glob('*.signal')):
                        break
                    time.sleep(0.2)
                else:
                    raise AssertionError('Paired receiver did not stop')
            stop = root / 'paired-stop.signal'
            paired = subprocess.Popen([sys.executable, '-B', '-m', 'studio.phone_media.paired_receiver',
                '--address', '127.0.0.1', '--port', '0', '--content-root', temp,
                '--stop-file', str(stop)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                url = paired.stdout.readline().strip()
                if not url.startswith('Address: '):
                    raise RuntimeError(paired.stderr.read())
                pin = paired.stdout.readline().strip().split(': ', 1)[1]
                pair_code = paired.stdout.readline().strip().split(': ', 1)[1]
                paired_port = int(re.search(r':(\d+)$', url).group(1))
                device = '00112233-4455-6677-8899-aabbccddeeff'
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.connect()
                assert hashlib.sha256(connection.sock.getpeercert(binary_form=True)).hexdigest() == pin
                connection.request('POST', '/pair', body=b'', headers={
                    'X-Phone-Code': pair_code, 'X-Device': device})
                response = connection.getresponse()
                data_token = json.loads(response.read())['token']
                assert response.status == 200
                connection.close()
                save_settings(root, True, '127.0.0.1')
                assert json.loads(settings_path(root).read_text(encoding='utf-8'))['enabled']
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.request('POST', '/pair', body=b'', headers={
                    'X-Phone-Code': pair_code, 'X-Device': device})
                response = connection.getresponse()
                assert response.status == 403
                response.read()
                connection.close()
                pairing_db = root / 'Phone Media' / 'Metadata' / 'Pairing' / 'devices.sqlite'
                assert data_token.encode() not in pairing_db.read_bytes()
                manifest['device'] = device
                manifest['scan_id'] = 'paired-scan'
                with zipfile.ZipFile(bundle, 'w') as archive:
                    archive.writestr('manifest.json', json.dumps(manifest))
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.request('POST', '/preview-bundle', body=bundle.read_bytes(), headers={
                    'Authorization': 'Bearer ' + data_token, 'X-Device': device})
                response = connection.getresponse()
                assert response.status == 200
                response.read()
                connection.close()
                camera_id = 'a' * 64
                catalogue.ingest(device, 'selection', [{'id': camera_id, 'revision': '1',
                    'folder': 'Camera', 'name': 'camera.jpg', 'size': 12}], {'Camera'}, 'scope-test')
                def scope(ids):
                    conn = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                    conn.request('POST', '/scope', body=json.dumps({'ids': ids, 'complete': True}).encode(),
                                 headers={'Authorization': 'Bearer ' + data_token, 'X-Device': device})
                    answer = conn.getresponse()
                    payload = json.loads(answer.read())
                    assert answer.status == 200
                    conn.close()
                    return payload
                assert scope([])['refresh'] == []
                assert not any(item['media_id'] == camera_id for item in catalogue.search())
                assert camera_id in scope([camera_id])['refresh']
                hash_ids = ['b' * 64, 'c' * 64]
                catalogue.ingest(device, 'selection', [{'id': value, 'revision': '1',
                    'folder': 'Selected', 'name': value[:1] + '.jpg', 'size': 12} for value in hash_ids],
                    {'Selected'}, 'hash-test')
                records = [{'id': value, 'revision': '1', 'sha256': 'd' * 64} for value in hash_ids]
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.request('POST', '/hashes', body=json.dumps({'volume': 'selection', 'items': records}).encode(),
                    headers={'Authorization': 'Bearer ' + data_token, 'X-Device': device})
                response = connection.getresponse()
                assert response.status == 200
                response.read()
                connection.close()
                assert ['b.jpg', 'c.jpg'] in catalogue.exact_matches()
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.request('POST', '/unpair', body=b'', headers={
                    'Authorization': 'Bearer ' + data_token, 'X-Device': device})
                response = connection.getresponse()
                assert response.status == 200
                response.read()
                connection.close()
                assert not json.loads(settings_path(root).read_text(encoding='utf-8'))['enabled']
                connection = http.client.HTTPSConnection('127.0.0.1', paired_port, context=context, timeout=10)
                connection.request('POST', '/preview-bundle', body=bundle.read_bytes(), headers={
                    'Authorization': 'Bearer ' + data_token, 'X-Device': device})
                response = connection.getresponse()
                assert response.status == 403
                response.read()
                connection.close()
                stop.write_text('stop', encoding='ascii')
                paired.wait(timeout=10)
                assert paired.returncode == 0
            finally:
                if paired.poll() is None:
                    paired.terminate()
                    paired.wait(timeout=10)
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    print('Local TLS receiver check passed')


if __name__ == '__main__':
    run()
