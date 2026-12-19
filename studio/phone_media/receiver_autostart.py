"""Optional paired receiver startup when the local Studio is launched."""
import argparse
import ipaddress
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def settings_path(content_root, create=True):
    base = Path(content_root).resolve()
    folder = (base / 'Phone Media' / 'Metadata' / 'Pairing').resolve()
    if not folder.is_relative_to(base):
        raise ValueError('Invalid pairing directory')
    if create:
        folder.mkdir(parents=True, exist_ok=True)
    return folder / 'autostart.json'


def save_settings(content_root, enabled, address=None):
    if enabled:
        ip = ipaddress.ip_address(address)
        if ip.version != 4 or not ip.is_private or ip.is_unspecified or ip.is_multicast:
            raise ValueError('Choose a private IPv4 address')
        from .paired_receiver import PairedStore
        if not PairedStore(Path(content_root).resolve() / 'Phone Media').devices():
            raise ValueError('Pair a phone first')
    target = settings_path(content_root)
    fd, name = tempfile.mkstemp(prefix='receiver-setting-', suffix='.tmp', dir=target.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as output:
            json.dump({'enabled': bool(enabled), 'address': address if enabled else None}, output)
        os.replace(name, target)
    finally:
        Path(name).unlink(missing_ok=True)


def start_if_enabled(content_root):
    config = settings_path(content_root, create=False)
    if not config.exists():
        return {'enabled': False}
    setting = json.loads(config.read_text(encoding='utf-8'))
    if not setting.get('enabled'):
        return {'enabled': False}
    from .paired_receiver import PairedStore
    if not PairedStore(Path(content_root).resolve() / 'Phone Media').devices():
        return {'enabled': False, 'reason': 'no paired devices'}
    address = str(setting.get('address', ''))
    ip = ipaddress.ip_address(address)
    if ip.version != 4 or not ip.is_private or ip.is_unspecified or ip.is_multicast:
        raise ValueError('Invalid saved receiver address')
    try:
        with socket.create_connection((address, 8768), timeout=1):
            return {'enabled': True, 'already_listening': True}
    except OSError:
        pass
    stop = config.parent / 'autostart.stop'
    if stop.is_symlink():
        raise ValueError('Invalid stop marker')
    stop.unlink(missing_ok=True)
    process = subprocess.Popen([sys.executable, '-B', '-m', 'studio.phone_media.paired_receiver',
        '--address', address, '--port', '8768', '--content-root', str(content_root),
        '--stop-file', str(stop)], cwd=str(Path(__file__).resolve().parents[2]),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    time.sleep(2)
    if process.poll() is not None:
        raise RuntimeError('Paired receiver failed to start')
    return {'enabled': True, 'started': True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--content-root', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(start_if_enabled(args.content_root)))


if __name__ == '__main__':
    main()
