"""One-shot, opt-in TLS receiver for an explicitly selected preview bundle."""
import argparse
import hashlib
import hmac
import ipaddress
import json
import secrets
import shutil
import ssl
import subprocess
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from .bundle import import_bundle
from .catalogue import Catalogue
from .transfer import stage_original

MAX_BUNDLE = 100_000_000
MAX_ORIGINAL = 2_000_000_000
EXTENSIONS = {'image/jpeg': '.jpg', 'image/heic': '.heic', 'image/heif': '.heif',
              'image/png': '.png', 'video/mp4': '.mp4', 'video/quicktime': '.mov',
              'video/x-matroska': '.mkv', 'video/webm': '.webm'}


def serve(address, port, content_root, requested=None, stop_file=None):
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or not ip.is_private or ip.is_multicast or ip.is_unspecified:
        raise ValueError('Choose a private IPv4 interface')
    openssl = Path(r'C:\Program Files\Git\usr\bin\openssl.exe')
    if not openssl.is_file():
        raise RuntimeError('Git OpenSSL is unavailable')
    secret = secrets.token_urlsafe(32)
    expires = time.monotonic() + 300
    root = Path(content_root).resolve() / 'Phone Media'
    catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
    asset = catalogue.asset_revision(*requested) if requested else None
    if asset and asset['mime'] not in EXTENSIONS:
        raise ValueError('Selected asset format is unsupported')
    attempts = 0
    completed = False
    with tempfile.TemporaryDirectory(prefix='phone-media-tls-') as temp:
        private_key = Path(temp) / 'server.key'
        certificate = Path(temp) / 'server.pem'
        subprocess.run([str(openssl), 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-keyout', str(private_key), '-out', str(certificate), '-days', '1',
                        '-subj', '/CN=Phone Media Local Session'],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        pem = certificate.read_text(encoding='ascii')
        fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert(pem)).hexdigest()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                nonlocal attempts, completed
                self.connection.settimeout(10)
                attempts += 1
                supplied = self.headers.get('X-Phone-Code', '')
                endpoint = '/original' if requested else '/preview-bundle'
                if self.path != endpoint or not hmac.compare_digest(supplied, secret):
                    self.send_error(403)
                    return
                if time.monotonic() > expires or completed:
                    self.send_error(410)
                    return
                try:
                    length = int(self.headers.get('Content-Length', '-1'))
                except ValueError:
                    self.send_error(400)
                    return
                if length <= 0 or length > (MAX_ORIGINAL if requested else MAX_BUNDLE):
                    self.send_error(413)
                    return
                try:
                    if requested:
                        if any(self.headers.get(key, '') != value for key, value in zip(
                                ('X-Device', 'X-Volume', 'X-Media-Id', 'X-Revision'), requested)):
                            raise ValueError('Wrong asset')
                        catalogue.asset_revision(*requested)
                        expected = self.headers.get('X-Original-SHA256', '').lower()
                        if len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
                            raise ValueError('Invalid checksum')
                        if asset['size'] and asset['size'] != length:
                            raise ValueError('Source size changed')
                        staging = root / '.Temporary' / 'Transfers'
                        staging.mkdir(parents=True, exist_ok=True)
                        if shutil.disk_usage(staging).free < length * 3:
                            raise ValueError('Not enough free disk space')
                        temp_dir = staging
                    else:
                        temp_dir = temp
                    incoming = tempfile.NamedTemporaryFile(suffix='.partial' if requested else '.zip',
                                                           dir=temp_dir, delete=False)
                    path = Path(incoming.name)
                    try:
                        with incoming:
                            remaining = length
                            while remaining:
                                if stop_file and Path(stop_file).exists():
                                    raise ValueError('Connection stopped')
                                part = self.rfile.read(min(remaining, 1024 * 1024))
                                if not part:
                                    raise ValueError('Incomplete bundle')
                                incoming.write(part)
                                remaining -= len(part)
                        if stop_file and Path(stop_file).exists():
                            raise ValueError('Connection stopped')
                        if requested:
                            result = stage_original(path, expected, staging, EXTENSIONS[asset['mime']])
                            try:
                                if stop_file and Path(stop_file).exists():
                                    raise ValueError('Connection stopped')
                                catalogue.record_transfer(*requested, result['sha256'], result['path'])
                            except Exception:
                                if not result['existing']:
                                    Path(result['path']).unlink(missing_ok=True)
                                raise
                        else:
                            result = import_bundle(catalogue, path, root / '.Temporary' / 'Previews')
                    finally:
                        path.unlink(missing_ok=True)
                    completed = True
                    payload = json.dumps(result).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except Exception:
                    self.send_error(400, 'Bundle could not be imported')

        class Server(HTTPServer):
            allow_reuse_address = True

        server = Server((address, port), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(certificate, private_key)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.timeout = 1
        print('Address: https://' + address + ':' + str(server.server_port), flush=True)
        print('Certificate SHA-256: ' + fingerprint, flush=True)
        print('One-time code: ' + secret, flush=True)
        print('Waiting up to five minutes for one ' + ('selected original.' if requested else 'preview bundle.'), flush=True)
        try:
            while (not completed and attempts < 5 and time.monotonic() < expires
                   and not (stop_file and Path(stop_file).exists())):
                server.handle_request()
        finally:
            server.server_close()
        return completed


def main():
    parser = argparse.ArgumentParser(description='Receive one preview bundle over pinned TLS')
    parser.add_argument('--address', required=True, help='private IPv4 address to bind')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--content-root', type=Path, required=True)
    parser.add_argument('--original-device')
    parser.add_argument('--original-volume')
    parser.add_argument('--original-id')
    parser.add_argument('--original-revision')
    parser.add_argument('--stop-file', type=Path)
    args = parser.parse_args()
    scope = (args.original_device, args.original_volume, args.original_id, args.original_revision)
    if any(scope) and not all(scope):
        parser.error('Provide all four original scope fields')
    if not serve(args.address, args.port, args.content_root, scope if all(scope) else None, args.stop_file):
        print('Session ended without a completed bundle.')


if __name__ == '__main__':
    main()
