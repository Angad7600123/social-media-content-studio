"""Local-only entry for preparing a selected original and editing privately."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from .catalogue import Catalogue
from .transfer import digest_file

def managed_record(phone_root, media_id):
    database = phone_root / 'Metadata' / 'PrivateStudio' / 'studio.sqlite'
    with sqlite3.connect(database) as db:
        row = db.execute('SELECT stored_path,sha256 FROM media WHERE id=?', (media_id,)).fetchone()
    if not row:
        raise ValueError('Private Studio media record is unavailable')
    path = Path(row[0]).resolve(strict=True)
    if not path.is_relative_to((phone_root / 'media').resolve()):
        raise ValueError('Private Studio media path is outside the managed folder')
    if digest_file(path) != row[1]:
        raise ValueError('Private Studio media checksum mismatch')
    return path, row[1]


def prepare_original(phone_root, scope):
    catalogue = Catalogue(phone_root / 'Metadata' / 'catalogue.sqlite')
    transfer = catalogue.get_transfer(*scope)
    checksum = transfer['sha256']
    if transfer['studio_media_id']:
        _, stored_hash = managed_record(phone_root, transfer['studio_media_id'])
        if stored_hash != checksum:
            raise ValueError('Previously linked file has changed')
        return {'id': transfer['studio_media_id'], 'sha256': checksum, 'existing': True}
    source = Path(transfer['staged_path']).resolve(strict=True)
    staging = (phone_root / '.Temporary' / 'Transfers').resolve()
    if not source.is_relative_to(staging) or digest_file(source) != checksum:
        raise ValueError('Verified staging file is unavailable or changed')
    if source.suffix.lower() not in ('.mp4', '.mov', '.mkv', '.webm'):
        raise ValueError('Private Studio currently prepares videos only')
    env = os.environ.copy()
    env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
    run = subprocess.run([sys.executable, '-m', 'studio.project_entry', 'prepare', str(source)],
                         capture_output=True, text=True, encoding='utf-8', errors='replace',
                         env=env, timeout=300)
    if run.returncode:
        raise ValueError('Private Studio preparation failed: ' + run.stderr[:1000])
    entries = json.loads(run.stdout)
    media = entries[0]['media']
    _, stored_hash = managed_record(phone_root, media['id'])
    if stored_hash != checksum:
        raise ValueError('Managed copy checksum mismatch')
    result = entries[0]['analysis']
    catalogue.link_studio(*scope, checksum, media['id'])
    # Staging may be shared by other selected assets with the same digest.
    # Keep it until a coordinated cleanup can check all live references.
    return {'id': media['id'], 'sha256': checksum, 'analysis': result}


def main():
    parser = argparse.ArgumentParser(description='Edit selected phone footage in isolated local Studio')
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare')
    for name in ('device', 'volume', 'media_id', 'revision'):
        prepare.add_argument(name)
    cleanup = commands.add_parser('cleanup-staged')
    for name in ('device', 'volume', 'media_id', 'revision'):
        cleanup.add_argument(name)
    args = parser.parse_args()
    root = Path(os.environ.get('PHONE_MEDIA_CONTENT_ROOT',
                os.environ.get('STUDIO_CONTENT_ROOT', r'D:\Social Contents'))).resolve() / 'Phone Media'
    scope = (args.device, args.volume, args.media_id, args.revision)
    if args.command == 'prepare':
        result = prepare_original(root, scope)
    else:
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        transfer = catalogue.get_transfer(*scope)
        catalogue.cleanup_linked_staging(transfer['staged_path'], root / '.Temporary' / 'Transfers',
                                          lambda media_id: managed_record(root, media_id)[1])
        result = {'staging_removed': True}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
