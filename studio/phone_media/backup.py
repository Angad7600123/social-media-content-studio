"""Local metadata snapshots, created without changing live databases."""
import hashlib
import json
import os
import sqlite3
import tempfile
import uuid
import zipfile
from pathlib import Path


DATABASES = {
    'catalogue.sqlite': 'Metadata/catalogue.sqlite',
    'local-categories.sqlite': 'Metadata/local-categories.sqlite',
    'smart-ranker.sqlite': 'Metadata/smart-ranker.sqlite',
    'usb-review.sqlite': 'Metadata/usb-review.sqlite',
    'usb-progress.sqlite': 'Metadata/usb-progress.sqlite',
    'private-studio.sqlite': 'Metadata/PrivateStudio/studio.sqlite',
    'paired-devices.sqlite': 'Metadata/Pairing/devices.sqlite',
}
PAIRING_FILES = {
    'receiver.pem': 'Metadata/Pairing/receiver.pem',
    'receiver-encrypted.key': 'Metadata/Pairing/receiver-encrypted.key',
    'receiver-password.dpapi': 'Metadata/Pairing/receiver-password.dpapi',
    'autostart.json': 'Metadata/Pairing/autostart.json',
}


def create_backup(phone_root):
    root = Path(phone_root).resolve(strict=True)
    folder = (root / 'Metadata' / 'Backups').resolve()
    if not folder.is_relative_to(root):
        raise ValueError('Backup folder is outside Phone Media')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / ('phone-metadata-' + uuid.uuid4().hex + '.zip')
    fd, name = tempfile.mkstemp(prefix='phone-backup-', suffix='.tmp', dir=folder)
    os.close(fd)
    temporary = Path(name)
    try:
        hashes = {}
        with tempfile.TemporaryDirectory(prefix='snapshot-', dir=folder) as workspace:
            with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
                for label, relative in DATABASES.items():
                    source = root / relative
                    if not source.exists():
                        continue
                    if source.is_symlink() or not source.resolve(strict=True).is_relative_to(root):
                        raise ValueError('Invalid database path')
                    snapshot = Path(workspace) / label
                    src = sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=30)
                    dst = sqlite3.connect(snapshot)
                    try:
                        src.backup(dst)
                    finally:
                        dst.close()
                        src.close()
                    with snapshot.open('rb') as stream:
                        hashes[label] = hashlib.file_digest(stream, 'sha256').hexdigest()
                    archive.write(snapshot, label)
                for label, relative in PAIRING_FILES.items():
                    source = root / relative
                    if not source.exists():
                        continue
                    if source.is_symlink() or not source.resolve(strict=True).is_relative_to(root):
                        raise ValueError('Invalid pairing path')
                    data = source.read_bytes()
                    if len(data) > 1_000_000:
                        raise ValueError('Pairing file is unexpectedly large')
                    hashes[label] = hashlib.sha256(data).hexdigest()
                    archive.writestr(label, data)
                archive.writestr('manifest.json', json.dumps({
                    'format': 1, 'files': hashes,
                    'notice': 'Metadata only. Media and projects require separate backups. DPAPI data requires the same Windows account.'
                }))
        os.rename(temporary, target)
        return {'path': str(target), 'files': sorted(hashes),
                'notice': 'Contains private metadata. Media files and projects are not included.'}
    finally:
        temporary.unlink(missing_ok=True)


def verify_backup(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or 'manifest.json' not in names:
            raise ValueError('Invalid backup')
        info = archive.getinfo('manifest.json')
        if info.file_size > 100_000:
            raise ValueError('Invalid manifest')
        manifest = json.loads(archive.read(info))
        entries = manifest.get('files')
        allowed = set(DATABASES) | set(PAIRING_FILES)
        if manifest.get('format') != 1 or not isinstance(entries, dict) or set(entries) - allowed:
            raise ValueError('Unsupported backup')
        if set(names) != set(entries) | {'manifest.json'}:
            raise ValueError('Unexpected backup contents')
        for name, expected in entries.items():
            item = archive.getinfo(name)
            if item.file_size > 500_000_000:
                raise ValueError('Backup item too large')
            digest = hashlib.sha256()
            with archive.open(item) as source:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('Backup checksum mismatch')
        return {'valid': True, 'files': sorted(entries),
                'notice': 'Checksums establish archive integrity, not completeness or recoverability.'}


def recover_copy(phone_root, backup_path):
    """Extract a verified archive into a new recovery folder, never over live data."""
    root = Path(phone_root).resolve(strict=True)
    base = (root / 'Metadata' / 'Recovery').resolve()
    if not base.is_relative_to(root):
        raise ValueError('Recovery folder is outside Phone Media')
    base.mkdir(parents=True, exist_ok=True)
    verify_backup(backup_path)
    target = base / ('recovery-' + uuid.uuid4().hex)
    target.mkdir()
    marker = target / 'INCOMPLETE.txt'
    marker.write_text('Recovery copy is incomplete. Do not use it.', encoding='utf-8')
    with zipfile.ZipFile(backup_path) as archive:
        if len(archive.namelist()) != len(set(archive.namelist())) or archive.getinfo('manifest.json').file_size > 100_000:
            raise ValueError('Invalid backup')
        manifest = json.loads(archive.read('manifest.json'))
        entries = manifest['files']
        allowed = set(DATABASES) | set(PAIRING_FILES)
        if manifest.get('format') != 1 or not isinstance(entries, dict) or set(entries) - allowed:
            raise ValueError('Unsupported backup')
        if set(archive.namelist()) != set(entries) | {'manifest.json'}:
            raise ValueError('Unexpected backup contents')
        for name, expected in entries.items():
            if archive.getinfo(name).file_size > 500_000_000:
                raise ValueError('Backup item too large')
            digest = hashlib.sha256()
            with archive.open(name) as source, (target / name).open('xb') as output:
                for chunk in iter(lambda: source.read(1024 * 1024), b''):
                    digest.update(chunk)
                    output.write(chunk)
            if digest.hexdigest() != expected:
                raise ValueError('Backup checksum mismatch')
    marker.unlink()
    (target / 'README.txt').write_text(
        'Recovery copy only. Live data was not replaced. Check paths, original files, and Windows account before any restore.',
        encoding='utf-8')
    return {'path': str(target), 'files': sorted(entries), 'live_data_changed': False}
