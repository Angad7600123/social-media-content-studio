"""Opt-in paired receiver for permitted preview bundles on a private interface."""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time
import zipfile
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .bundle import import_bundle
from .catalogue import Catalogue
from .windows_secret import protect, unprotect
from .network import validate_receiver_address
from .remote_work import RemoteWork

MAX_BUNDLE = 100_000_000
OPENSSL = Path(r'C:\Program Files\Git\usr\bin\openssl.exe')


class PairedStore:
    def __init__(self, root):
        self.folder = Path(root) / 'Metadata' / 'Pairing'
        self.folder.mkdir(parents=True, exist_ok=True)
        if not self.folder.resolve().is_relative_to(Path(root).resolve()):
            raise ValueError('Pairing directory is outside Phone Media')
        self.database = self.folder / 'devices.sqlite'
        with self.connect() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS devices (
                device TEXT PRIMARY KEY, token_hash TEXT NOT NULL,
                paired_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)''')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database, timeout=30)
        try:
            with db:
                yield db
        finally:
            db.close()

    def certificate(self):
        cert = self.folder / 'receiver.pem'
        key = self.folder / 'receiver-encrypted.key'
        password_file = self.folder / 'receiver-password.dpapi'
        files = (cert, key, password_file)
        if any(path.exists() for path in files) and not all(path.is_file() for path in files):
            raise RuntimeError('Incomplete pairing identity. Restore its backup before continuing.')
        if not cert.exists():
            if not OPENSSL.is_file():
                raise RuntimeError('Git OpenSSL is unavailable')
            password = secrets.token_urlsafe(36)
            with tempfile.TemporaryDirectory(prefix='phone-cert-', dir=self.folder) as temporary:
                temp = Path(temporary)
                env = os.environ.copy()
                env['PHONE_MEDIA_CERT_PASSWORD'] = password
                subprocess.run([str(OPENSSL), 'req', '-x509', '-newkey', 'rsa:2048',
                    '-keyout', str(temp / 'key.pem'), '-out', str(temp / 'cert.pem'), '-days', '365',
                    '-passout', 'env:PHONE_MEDIA_CERT_PASSWORD', '-subj', '/CN=Phone Media Paired Receiver'],
                    env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                (temp / 'password.dpapi').write_bytes(protect(password.encode('ascii')))
                # Exclusive creation prevents replacing an existing identity.
                for source, destination in ((temp / 'key.pem', key), (temp / 'cert.pem', cert),
                                            (temp / 'password.dpapi', password_file)):
                    with source.open('rb') as src, destination.open('xb') as dst:
                        dst.write(src.read())
        password = unprotect(password_file.read_bytes()).decode('ascii')
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text(encoding='ascii'))).hexdigest()
        return cert, key, password, fingerprint

    def pair(self, device):
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        with self.connect() as db:
            db.execute('''INSERT INTO devices(device,token_hash) VALUES(?,?)
                ON CONFLICT(device) DO UPDATE SET token_hash=excluded.token_hash,paired_at=CURRENT_TIMESTAMP''',
                (device, digest))
        return token

    def authorized(self, device, token):
        with self.connect() as db:
            row = db.execute('SELECT token_hash FROM devices WHERE device=?', (device,)).fetchone()
        if not row or len(token) > 256:
            return False
        try:
            digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        except UnicodeEncodeError:
            return False
        return hmac.compare_digest(digest, row[0])

    def unpair(self, device, token=None):
        with self.connect() as db:
            if token is None:
                return db.execute('DELETE FROM devices WHERE device=?', (device,)).rowcount
            digest = hashlib.sha256(token.encode('ascii')).hexdigest()
            return db.execute('DELETE FROM devices WHERE device=? AND token_hash=?', (device, digest)).rowcount

    def devices(self):
        with self.connect() as db:
            return [{'device': row[0], 'paired_at': row[1]}
                    for row in db.execute('SELECT device,paired_at FROM devices ORDER BY paired_at')]

    def import_if_authorized(self, device, token, action):
        digest = hashlib.sha256(token.encode('ascii')).hexdigest()
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT token_hash FROM devices WHERE device=?', (device,)).fetchone()
            if not row or not hmac.compare_digest(row[0], digest):
                raise ValueError('Pairing revoked')
            return action()


def serve(address, port, content_root, stop_file=None):
    validate_receiver_address(address)
    root = Path(content_root).resolve() / 'Phone Media'
    store = PairedStore(root)
    work = RemoteWork(root)
    cert, key, password, fingerprint = store.certificate()
    catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
    pair_code = secrets.token_urlsafe(32)
    pair_expires = time.monotonic() + 300
    pair_used = False
    pair_failures = 0
    pair_lock = threading.Lock()
    transfer_lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def client_transport(self):
            ip = self.client_address[0] if self.client_address else ''
            if ip == '127.0.0.1':
                return 'usb-adb'
            if ip.startswith('100.'):
                try:
                    import ipaddress
                    if ipaddress.ip_address(ip) in ipaddress.ip_network('100.64.0.0/10'):
                        return 'tailscale'
                except ValueError:
                    pass
            return 'lan'

        def record_transport(self, transport):
            try:
                meta = root / 'Metadata' / 'Pairing' / 'last-transport.json'
                meta.parent.mkdir(parents=True, exist_ok=True)
                meta.write_text(json.dumps({'transport': transport, 'updated': int(time.time())}), encoding='utf-8')
            except OSError:
                pass
        def log_message(self, *_):
            pass

        def answer(self, status, payload):
            output = json.dumps(payload).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(output)))
            self.end_headers()
            self.wfile.write(output)

        def do_POST(self):
            nonlocal pair_used, pair_failures
            self.connection.settimeout(60)
            device = self.headers.get('X-Device', '')
            if not re.fullmatch(r'[a-f0-9-]{36}', device):
                self.send_error(400)
                return
            if self.path == '/pair':
                supplied = self.headers.get('X-Phone-Code', '')
                with pair_lock:
                    if (pair_used or pair_failures >= 5 or time.monotonic() > pair_expires
                            or not hmac.compare_digest(supplied, pair_code)):
                        pair_failures += 1
                        self.send_error(403)
                        return
                    work.clear_device(device)
                    token = store.pair(device)
                    pair_used = True
                self.answer(200, {'token': token})
                return
            bearer = self.headers.get('Authorization', '')
            token = bearer[7:] if bearer.startswith('Bearer ') else ''
            if not store.authorized(device, token):
                self.send_error(403)
                return
            if self.path == '/unpair':
                with transfer_lock:
                    if not store.unpair(device, token):
                        self.send_error(403)
                        return
                    work.clear_device(device)
                    catalogue.revoke_device(device)
                    if not store.devices():
                        from .receiver_autostart import save_settings
                        save_settings(content_root, False)
                self.answer(200, {'unpaired': True})
                return
            if self.path == '/status':
                try:
                    transport = self.client_transport()
                    self.record_transport(transport)
                    with transfer_lock:
                        def read_status():
                            pending = work.pending(
                                device,
                                supports_all=self.headers.get('X-Phone-Media-Protocol') in ('2', '3'),
                                supports_original=self.headers.get('X-Phone-Media-Protocol') == '3',
                            )
                            counts = work.counts(device)
                            review_info = {'state': 'idle', 'analysed': 0, 'indexed': 0, 'pending': 0, 'message': 'No review queued', 'updated': None}
                            review_db = root / 'Metadata' / 'usb-review.sqlite'
                            if review_db.is_file():
                                try:
                                    with sqlite3.connect(f'file:{review_db}?mode=ro', uri=True, timeout=5) as rdb:
                                        row = rdb.execute('SELECT state,indexed,message,updated FROM run_status WHERE id=1').fetchone()
                                        states = dict(rdb.execute('SELECT state,COUNT(*) FROM items GROUP BY state').fetchall())
                                        if row:
                                            review_info = {
                                                'state': row[0],
                                                'indexed': row[1],
                                                'analysed': states.get('analysed', 0),
                                                'pending': states.get('pending', 0),
                                                'message': row[2] or '',
                                                'updated': row[3],
                                            }
                                except sqlite3.Error:
                                    pass
                            cat_count = 0
                            try:
                                with sqlite3.connect(f'file:{catalogue.path}?mode=ro', uri=True, timeout=5) as cdb:
                                    cat_count = cdb.execute('SELECT COUNT(*) FROM assets WHERE device=?', (device,)).fetchone()[0]
                            except sqlite3.Error:
                                pass
                            return {
                                'paired': True,
                                'transport': transport,
                                'server_time': int(time.time()),
                                'review': review_info,
                                'work': {
                                    'pending_count': counts['pending'],
                                    'next_action': pending['action'] if pending else None,
                                    'next_folders': pending.get('folders') if pending else None,
                                },
                                'catalogue_assets': cat_count,
                                'trash_pending_count': work.trash_count(device),
                            }
                        payload = store.import_if_authorized(device, token, read_status)
                    self.answer(200, payload)
                except Exception:
                    self.send_error(403)
                return
            if self.path == '/trash-queue':
                try:
                    with transfer_lock:
                        payload = store.import_if_authorized(
                            device, token,
                            lambda: {'items': work.pending_trash(device, limit=50),
                                     'total_queued': work.trash_count(device)},
                        )
                    self.answer(200, payload)
                except Exception:
                    self.send_error(403)
                return
            if self.path == '/trash-confirm':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                    if size < 2 or size > 200_000:
                        raise ValueError('Invalid trash confirm size')
                    body = json.loads(self.rfile.read(size))
                    trashed = body.get('trashed') if isinstance(body, dict) else None
                    missing = body.get('missing') if isinstance(body, dict) else None
                    if not isinstance(trashed, list) or (missing is not None and not isinstance(missing, list)):
                        raise ValueError('Invalid trash confirm body')
                    with transfer_lock:
                        def apply_confirm():
                            res = work.confirm_trash(device, trashed, missing or [])
                            marked = 0
                            for mid, rev in res['confirmed']:
                                if catalogue.mark_trashed(device, mid, rev):
                                    marked += 1
                            return {'confirmed': marked, 'missing': res['missing'],
                                    'remaining_queued': work.trash_count(device)}
                        payload = store.import_if_authorized(device, token, apply_confirm)
                    self.answer(200, payload)
                except Exception as exc:
                    print(f'trash-confirm rejected ({type(exc).__name__})', flush=True)
                    self.send_error(400, 'Trash confirmation rejected')
                return
            if self.path == '/work':
                try:
                    with transfer_lock:
                        pending = store.import_if_authorized(device, token,
                            lambda: work.pending(device, supports_all=self.headers.get('X-Phone-Media-Protocol') in ('2', '3'),
                                supports_original=self.headers.get('X-Phone-Media-Protocol') == '3'))
                    self.answer(200, {'work': pending})
                except Exception:
                    self.send_error(403)
                return
            if self.path == '/work/complete':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                    if size < 2 or size > 1024:
                        raise ValueError('Invalid work response')
                    body = json.loads(self.rfile.read(size))
                    with transfer_lock:
                        store.import_if_authorized(device, token, lambda: work.complete(device, body['id']))
                    self.answer(200, {'completed': True})
                except Exception:
                    self.send_error(400, 'Work completion rejected')
                return
            if self.path == '/scope':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                    if size < 2 or size > 1_500_000:
                        raise ValueError('Invalid scope size')
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict) or not isinstance(body.get('ids'), list) or not isinstance(body.get('complete'), bool):
                        raise ValueError('Invalid scope')
                    with transfer_lock:
                        refresh = store.import_if_authorized(device, token,
                            lambda: catalogue.reconcile_camera_scope(device, body['ids'], body['complete']))
                    self.answer(200, {'refresh': refresh})
                except Exception:
                    self.send_error(400, 'Camera scope could not be reconciled')
                return
            if self.path == '/hashes':
                try:
                    size = int(self.headers.get('Content-Length', '-1'))
                    if size < 2 or size > 100_000:
                        raise ValueError('Invalid hash payload')
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict) or body.get('volume') != 'selection':
                        raise ValueError('Invalid volume')
                    with transfer_lock:
                        store.import_if_authorized(device, token,
                            lambda: catalogue.record_original_hashes(device, 'selection', body['items']))
                    self.answer(200, {'saved': len(body['items'])})
                except Exception:
                    self.send_error(400, 'Hashes could not be recorded')
                return
            if self.path == '/requested-original':
                if self.headers.get('X-Phone-Media-Protocol') != '3':
                    self.send_error(400, 'Unsupported request')
                    return
                path = None
                staged = None
                recorded = False
                try:
                    from .receiver import EXTENSIONS, MAX_ORIGINAL
                    from .transfer import stage_original
                    work_id = self.headers.get('X-Work-Id', '')
                    checksum = self.headers.get('X-Original-SHA256', '').lower()
                    length = int(self.headers.get('Content-Length', '-1'))
                    if (not re.fullmatch(r'[a-f0-9-]{36}', work_id) or
                            not re.fullmatch(r'[a-f0-9]{64}', checksum) or not 0 < length <= MAX_ORIGINAL):
                        raise ValueError('Invalid original request')
                    requested = work.pending(device, supports_all=True, supports_original=True)
                    if (not requested or requested['id'] != work_id or requested['action'] != 'original_item'
                            or requested['size'] != length):
                        raise ValueError('Original request expired or changed')
                    identity = (device, requested['volume'], requested['asset_id'], requested['revision'])
                    asset = catalogue.asset_revision(*identity)
                    if asset['size'] != length or asset['mime'] not in EXTENSIONS:
                        raise ValueError('Original is unavailable or unsupported')
                    staging = root / '.Temporary' / 'Transfers'
                    staging.mkdir(parents=True, exist_ok=True)
                    if not staging.resolve().is_relative_to(root.resolve()):
                        raise ValueError('Original staging unavailable')
                    for old in staging.iterdir():
                        if not re.fullmatch(r'remote-original-[a-z0-9_]+\.partial', old.name) or old.is_symlink():
                            continue
                        try:
                            if old.is_file() and time.time() - old.stat().st_mtime > 24 * 3600:
                                old.unlink(missing_ok=True)
                        except OSError:
                            pass
                    if shutil.disk_usage(staging).free < length * 3:
                        raise ValueError('Not enough space for original staging')
                    incoming = tempfile.NamedTemporaryFile(prefix='remote-original-', suffix='.partial', dir=staging, delete=False)
                    path = Path(incoming.name)
                    with incoming:
                        remaining = length
                        while remaining:
                            if ((stop_file and Path(stop_file).exists()) or not store.authorized(device, token)
                                    or work.pending(device, supports_all=True, supports_original=True) != requested):
                                raise ValueError('Original request cancelled')
                            part = self.rfile.read(min(remaining, 1024 * 1024))
                            if not part:
                                raise ValueError('Incomplete transfer')
                            incoming.write(part)
                            remaining -= len(part)
                    with transfer_lock:
                        if (not store.authorized(device, token) or (stop_file and Path(stop_file).exists()) or
                                work.pending(device, supports_all=True, supports_original=True) != requested):
                            raise ValueError('Original request cancelled')
                        catalogue.asset_revision(*identity)
                        staged = stage_original(path, checksum, staging, EXTENSIONS[asset['mime']])
                        if work.pending(device, supports_all=True, supports_original=True) != requested:
                            raise ValueError('Original request expired')
                        catalogue.record_transfer(*identity, staged['sha256'], staged['path'])
                        recorded = True
                        work.complete(device, work_id, original_received=True)
                    self.answer(200, {'received': True})
                except Exception:
                    if staged and not staged['existing'] and not recorded:
                        Path(staged['path']).unlink(missing_ok=True)
                    self.send_error(400, 'Original could not be received')
                finally:
                    if path:
                        path.unlink(missing_ok=True)
                return
            if self.path != '/preview-bundle':
                self.send_error(404)
                return
            try:
                work_id = self.headers.get('X-Work-Id', '')
                if work_id and not re.fullmatch(r'[a-f0-9-]{36}', work_id):
                    raise ValueError('Invalid work request')
                if work_id:
                    requested_work = work.pending(device, supports_all=self.headers.get('X-Phone-Media-Protocol') in ('2', '3'),
                                                  supports_original=self.headers.get('X-Phone-Media-Protocol') == '3')
                    if not requested_work or requested_work['id'] != work_id:
                        raise ValueError('Work request expired or unavailable')
                length = int(self.headers.get('Content-Length', '-1'))
                if length <= 0 or length > MAX_BUNDLE:
                    raise ValueError('Invalid size')
                upload_root = root / '.Temporary' / 'Uploads'
                upload_root.mkdir(parents=True, exist_ok=True)
                if not upload_root.resolve().is_relative_to(root.resolve()):
                    raise ValueError('Invalid upload location')
                incoming = tempfile.NamedTemporaryFile(suffix='.zip', dir=upload_root, delete=False)
                path = Path(incoming.name)
                try:
                    with incoming:
                        remaining = length
                        while remaining:
                            if stop_file and Path(stop_file).exists():
                                raise ValueError('Connection stopped')
                            if not store.authorized(device, token):
                                raise ValueError('Pairing revoked')
                            part = self.rfile.read(min(remaining, 1024 * 1024))
                            if not part:
                                raise ValueError('Incomplete transfer')
                            incoming.write(part)
                            remaining -= len(part)
                    with zipfile.ZipFile(path) as archive:
                        info = archive.getinfo('manifest.json')
                        if info.file_size > 2_000_000:
                            raise ValueError('Manifest too large')
                        manifest = json.loads(archive.read(info))
                        if manifest.get('device') != device:
                            raise ValueError('Device mismatch')
                        if work_id:
                            items = manifest.get('items')
                            if not isinstance(items, list):
                                raise ValueError('Invalid requested bundle')
                            if requested_work['action'] == 'preview_item':
                                if (len(items) != 1 or str(items[0].get('id')) != requested_work['asset_id']
                                        or str(items[0].get('revision')) != requested_work['revision']
                                        or items[0].get('size') != requested_work['size']):
                                    raise ValueError('Requested item changed')
                            elif (len(items) > 50 or not items or
                                  (requested_work['action'] == 'scan_camera' and
                                   any(item.get('folder') != 'Camera' for item in items)) or
                                  (requested_work['action'] == 'scan_all' and
                                   any(item.get('folder') not in requested_work['folders'] for item in items)) or
                                  requested_work['action'] not in ('scan_camera', 'scan_all')):
                                raise ValueError('Requested Camera scope changed')
                    with transfer_lock:
                        if not store.authorized(device, token) or (stop_file and Path(stop_file).exists()):
                            raise ValueError('Pairing revoked')
                        if work_id:
                            current_work = work.pending(device, supports_all=self.headers.get('X-Phone-Media-Protocol') in ('2', '3'),
                                                        supports_original=self.headers.get('X-Phone-Media-Protocol') == '3')
                            if not current_work or current_work != requested_work:
                                raise ValueError('Work request expired or changed')
                        result = store.import_if_authorized(device, token,
                            lambda: import_bundle(catalogue, path, root / '.Temporary' / 'Previews'))
                    self.answer(200, result)
                finally:
                    path.unlink(missing_ok=True)
            except Exception as exc:
                print(f'preview-bundle rejected ({type(exc).__name__})', flush=True)
                self.send_error(400, 'Bundle could not be imported')

    class Server(ThreadingHTTPServer):
        allow_reuse_address = True
        daemon_threads = False

    server = Server((address, port), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key, password=password)
    server.socket = context.wrap_socket(server.socket, server_side=True)
    server.timeout = 1

    # Also bind strictly to 127.0.0.1 for USB `adb reverse` dual transport
    loopback_server = None
    stopped_flag = threading.Event()
    if address != '127.0.0.1':
        try:
            loopback_server = Server(('127.0.0.1', server.server_port), Handler)
            loopback_server.socket = context.wrap_socket(loopback_server.socket, server_side=True)
            loopback_server.timeout = 1
            def serve_loopback():
                try:
                    while not stopped_flag.is_set() and not (stop_file and Path(stop_file).exists()):
                        loopback_server.handle_request()
                finally:
                    loopback_server.server_close()
            threading.Thread(target=serve_loopback, daemon=True).start()
        except OSError:
            loopback_server = None

    def adb_reverse_watcher():
        from . import adb_bridge
        while not stopped_flag.is_set() and not (stop_file and Path(stop_file).exists()):
            try:
                adb_bridge.ensure_reverse(port=server.server_port)
            except Exception:
                pass
            stopped_flag.wait(10)

    threading.Thread(target=adb_reverse_watcher, daemon=True).start()

    print('Address: https://' + address + ':' + str(server.server_port), flush=True)
    print('Certificate SHA-256: ' + fingerprint, flush=True)
    print('Pairing code: ' + pair_code, flush=True)
    print('Receiver is active. Pairing code expires after five minutes.', flush=True)
    try:
        while not (stop_file and Path(stop_file).exists()):
            server.handle_request()
    finally:
        stopped_flag.set()
        server.server_close()


def main():
    parser = argparse.ArgumentParser(description='Start paired local preview receiver')
    parser.add_argument('--address', required=True)
    parser.add_argument('--port', type=int, default=8768)
    parser.add_argument('--content-root', type=Path, required=True)
    parser.add_argument('--stop-file', type=Path)
    args = parser.parse_args()
    serve(args.address, args.port, args.content_root, args.stop_file)


if __name__ == '__main__':
    main()
