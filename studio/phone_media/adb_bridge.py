"""Safe local ADB reverse-tunnel bridge for dual USB + Tailscale phone sync."""
import os
import shutil
import subprocess
from pathlib import Path


def find_adb():
    candidate = Path(os.environ.get('LOCALAPPDATA', '')) / 'Android' / 'Sdk' / 'platform-tools' / 'adb.exe'
    if candidate.is_file():
        return str(candidate)
    return shutil.which('adb')


def _run(adb, *args, timeout=6):
    return subprocess.run(
        [adb, *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
    )


def connected_serials(adb=None):
    adb = adb or find_adb()
    if not adb:
        return []
    try:
        res = _run(adb, 'devices')
        if res.returncode != 0:
            return []
        lines = res.stdout.splitlines()[1:]
        return [line.split('\t', 1)[0].strip() for line in lines if '\tdevice' in line]
    except (OSError, subprocess.SubprocessError):
        return []


def has_reverse(adb=None, serial=None, port=8768):
    adb = adb or find_adb()
    if not adb:
        return False
    args = ['-s', serial] if serial else []
    args.extend(['reverse', '--list'])
    try:
        res = _run(adb, *args)
        if res.returncode != 0:
            return False
        needle = f'tcp:{int(port)} tcp:{int(port)}'
        return needle in res.stdout
    except (OSError, subprocess.SubprocessError):
        return False


def ensure_reverse(port=8768):
    """Ensure `adb reverse tcp:<port> tcp:<port>` is set when one USB phone is authorized."""
    adb = find_adb()
    if not adb:
        return {'available': False, 'connected': False, 'count': 0, 'reverse_active': False}
    serials = connected_serials(adb)
    if len(serials) != 1:
        return {'available': True, 'connected': bool(serials), 'count': len(serials), 'reverse_active': False}
    serial = serials[0]
    try:
        res = _run(adb, '-s', serial, 'reverse', f'tcp:{int(port)}', f'tcp:{int(port)}')
        ok = res.returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    return {
        'available': True,
        'connected': True,
        'count': 1,
        'reverse_active': ok,
    }


def status(port=8768):
    """Return a privacy-safe summary (no serial numbers) of USB ADB connectivity."""
    adb = find_adb()
    if not adb:
        return {'available': False, 'connected': False, 'count': 0, 'model': None, 'reverse_active': False}
    serials = connected_serials(adb)
    if not serials:
        return {'available': True, 'connected': False, 'count': 0, 'model': None, 'reverse_active': False}
    model = None
    rev = False
    if len(serials) == 1:
        serial = serials[0]
        try:
            mres = _run(adb, '-s', serial, 'shell', 'getprop', 'ro.product.model', timeout=4)
            if mres.returncode == 0:
                model = mres.stdout.strip()[:60] or None
        except (OSError, subprocess.SubprocessError):
            pass
        rev = has_reverse(adb, serial, port=port)
    return {
        'available': True,
        'connected': True,
        'count': len(serials),
        'model': model,
        'reverse_active': rev,
    }
