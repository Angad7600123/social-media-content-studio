"""One-shot, opt-in TLS receiver for an explicitly selected preview bundle."""
import argparse
import hashlib
import hmac
import ipaddress
import json
import secrets
import ssl
import subprocess
import tempfile
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from .bundle import import_bundle
from .catalogue import Catalogue

MAX_BUNDLE = 100_000_000


def serve(address, port, content_root):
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
                self.connection.settimeout(30)
                attempts += 1
                supplied = self.headers.get('X-Phone-Code', '')
                if self.path != '/preview-bundle' or not hmac.compare_digest(supplied, secret):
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
                if length <= 0 or length > MAX_BUNDLE:
                    self.send_error(413)
                    return
                try:
                    with tempfile.NamedTemporaryFile(suffix='.zip', dir=temp, delete=False) as incoming:
                        remaining = length
                        while remaining:
                            part = self.rfile.read(min(remaining, 1024 * 1024))
                            if not part:
                                raise ValueError('Incomplete bundle')
                            incoming.write(part)
                            remaining -= len(part)
                        path = Path(incoming.name)
                    result = import_bundle(catalogue, path, root / '.Temporary' / 'Previews')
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
        print('Waiting up to five minutes for one preview bundle.', flush=True)
        try:
            while not completed and attempts < 5 and time.monotonic() < expires:
                server.handle_request()
        finally:
            server.server_close()
        return completed


def main():
    parser = argparse.ArgumentParser(description='Receive one preview bundle over pinned TLS')
    parser.add_argument('--address', required=True, help='private IPv4 address to bind')
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--content-root', type=Path, required=True)
    args = parser.parse_args()
    if not serve(args.address, args.port, args.content_root):
        print('Session ended without a completed bundle.')


if __name__ == '__main__':
    main()
