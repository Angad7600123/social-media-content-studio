"""Short-lived one-download APK delivery bound to the local Tailscale interface."""
import argparse
import hmac
import ipaddress
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from .network import validate_receiver_address


def serve(address, port, apk, lifetime=300):
    validate_receiver_address(address)
    if ipaddress.ip_address(address) not in ipaddress.ip_network('100.64.0.0/10'):
        raise ValueError('APK delivery requires this laptop\'s Tailscale address')
    apk = Path(apk).resolve(strict=True)
    if not apk.is_file() or apk.suffix.lower() != '.apk' or apk.stat().st_size > 200_000_000:
        raise ValueError('APK unavailable')
    token = secrets.token_urlsafe(32)
    expiry = time.monotonic() + lifetime
    complete = False

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            nonlocal complete
            if complete or time.monotonic() >= expiry or not hmac.compare_digest(self.path, '/'+token):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/vnd.android.package-archive')
            self.send_header('Content-Disposition', 'attachment; filename="phone-media-companion.apk"')
            self.send_header('Content-Length', str(apk.stat().st_size))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            try:
                with apk.open('rb') as source:
                    while True:
                        chunk = source.read(1024 * 1024)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                complete = True
            except OSError:
                pass

    server = HTTPServer((address, port), Handler)
    server.timeout = 1
    print(f'http://{address}:{server.server_port}/{token}', flush=True)
    try:
        while not complete and time.monotonic() < expiry:
            server.handle_request()
    finally:
        server.server_close()
    return complete


def main():
    parser = argparse.ArgumentParser(description='Share a companion APK once over Tailscale')
    parser.add_argument('--address', required=True)
    parser.add_argument('--port', type=int, default=8770)
    parser.add_argument('--apk', type=Path, required=True)
    args = parser.parse_args()
    serve(args.address, args.port, args.apk)


if __name__ == '__main__':
    main()
