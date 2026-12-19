"""Exercise one local TLS session with synthetic data and no phone access."""
import hashlib
import http.client
import json
import re
import ssl
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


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
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)
    print('Local TLS receiver check passed')


if __name__ == '__main__':
    run()
