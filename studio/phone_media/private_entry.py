"""Local-only entry for preparing a selected original and editing privately."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
from contextlib import closing
from urllib.parse import quote
from studio.project_entry import request
from pathlib import Path
from .catalogue import Catalogue
from .transfer import digest_file, stage_original

def managed_record(phone_root, media_id):
    database = phone_root / 'Metadata' / 'PrivateStudio' / 'studio.sqlite'
    with closing(sqlite3.connect(database)) as db:
        row = db.execute('SELECT stored_path,sha256 FROM media WHERE id=?', (media_id,)).fetchone()
    if not row:
        raise ValueError('Private Studio media record is unavailable')
    path = Path(row[0]).resolve(strict=True)
    if not path.is_relative_to((phone_root / 'media').resolve()):
        raise ValueError('Private Studio media path is outside the managed folder')
    if digest_file(path) != row[1]:
        raise ValueError('Private Studio media checksum mismatch')
    return path, row[1]


def photo_record(phone_root, path):
    photo_root = (phone_root / 'Originals' / 'Photos').resolve()
    if not photo_root.is_relative_to(phone_root.resolve()):
        raise ValueError('Photo folder is outside Phone Media')
    candidate = Path(path)
    if candidate.is_symlink():
        raise ValueError('Photo link is not allowed')
    candidate = candidate.resolve(strict=True)
    if not candidate.is_relative_to(photo_root) or not candidate.is_file():
        raise ValueError('Photo is outside the selected originals folder')
    return candidate, digest_file(candidate)


def prepare_original(phone_root, scope):
    catalogue = Catalogue(phone_root / 'Metadata' / 'catalogue.sqlite')
    transfer = catalogue.get_transfer(*scope)
    checksum = transfer['sha256']
    asset = catalogue.asset_revision(*scope)
    if transfer['photo_path']:
        _, stored_hash = photo_record(phone_root, transfer['photo_path'])
        if stored_hash != checksum:
            raise ValueError('Previously linked photo has changed')
        return {'kind': 'photo', 'sha256': checksum, 'existing': True}
    if transfer['studio_media_id']:
        _, stored_hash = managed_record(phone_root, transfer['studio_media_id'])
        if stored_hash != checksum:
            raise ValueError('Previously linked file has changed')
        return {'id': transfer['studio_media_id'], 'sha256': checksum, 'existing': True}
    source = Path(transfer['staged_path']).resolve(strict=True)
    staging = (phone_root / '.Temporary' / 'Transfers').resolve()
    if not source.is_relative_to(staging) or digest_file(source) != checksum:
        raise ValueError('Verified staging file is unavailable or changed')
    if asset['mime'] in ('image/jpeg', 'image/png', 'image/heic', 'image/heif'):
        photo_root = (phone_root / 'Originals' / 'Photos').resolve()
        if not photo_root.is_relative_to(phone_root.resolve()):
            raise ValueError('Photo folder is outside Phone Media')
        saved = stage_original(source, checksum, photo_root)
        if photo_record(phone_root, saved['path'])[1] != checksum:
            raise ValueError('Saved photo checksum mismatch')
        catalogue.link_photo(*scope, checksum, saved['path'])
        return {'kind': 'photo', 'sha256': checksum, 'existing': saved['existing']}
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
    return {'kind': 'video', 'id': media['id'], 'sha256': checksum, 'analysis': result}


def main():
    parser = argparse.ArgumentParser(description='Edit selected phone footage in isolated local Studio')
    commands = parser.add_subparsers(dest='command', required=True)
    prepare = commands.add_parser('prepare')
    for name in ('device', 'volume', 'media_id', 'revision'):
        prepare.add_argument(name)
    cleanup = commands.add_parser('cleanup-staged')
    for name in ('device', 'volume', 'media_id', 'revision'):
        cleanup.add_argument(name)
    transcription = commands.add_parser('transcribe')
    for name in ('device', 'volume', 'media_id', 'revision'):
        transcription.add_argument(name)
    scenes = commands.add_parser('scenes')
    for name in ('device', 'volume', 'media_id', 'revision'):
        scenes.add_argument(name)
    args = parser.parse_args()
    root = Path(os.environ.get('PHONE_MEDIA_CONTENT_ROOT',
                os.environ.get('STUDIO_CONTENT_ROOT', r'D:\Social Contents'))).resolve() / 'Phone Media'
    scope = (args.device, args.volume, args.media_id, args.revision)
    if args.command == 'prepare':
        result = prepare_original(root, scope)
    elif args.command == 'cleanup-staged':
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        transfer = catalogue.get_transfer(*scope)
        catalogue.cleanup_linked_staging(transfer['staged_path'], root / '.Temporary' / 'Transfers',
                                          lambda media_id: managed_record(root, media_id)[1],
                                          lambda path: photo_record(root, path)[1])
        result = {'staging_removed': True}
    else:
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        transfer = catalogue.get_transfer(*scope)
        if not transfer['studio_media_id']:
            raise ValueError('Prepare the selected original before transcription')
        _, checksum = managed_record(root, transfer['studio_media_id'])
        if checksum != transfer['sha256']:
            raise ValueError('Managed original checksum mismatch')
        if args.command == 'transcribe':
            transcript = request('POST', 'http://127.0.0.1:8767/media/' +
                                 quote(transfer['studio_media_id'], safe='') + '/transcribe', {})
            catalogue.save_transcript(*scope, transcript['segments'])
            result = {'segments': len(transcript['segments']), 'language': transcript.get('language'),
                      'notice': 'Transcript stored locally. Review it before relying on it.'}
        else:
            detected = request('POST', 'http://127.0.0.1:8767/media/' +
                               quote(transfer['studio_media_id'], safe='') + '/scenes', {})
            catalogue.save_scenes(*scope, detected['scenes'])
            result = {'scenes': len(detected['scenes']),
                      'notice': 'Scene boundaries are suggestions. Inspect playback before editing.'}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
