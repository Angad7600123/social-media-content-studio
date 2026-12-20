"""Operate the local phone catalogue using an explicitly supplied manifest."""
import argparse
import json
import os
from pathlib import Path
from .catalogue import Catalogue


def main():
    parser = argparse.ArgumentParser(description='Local phone media catalogue')
    parser.add_argument('--db', type=Path, default=Path(os.environ.get(
        'STUDIO_CONTENT_ROOT', r'D:\Social Contents')) / 'Phone Media' / 'Metadata' / 'catalogue.sqlite')
    commands = parser.add_subparsers(dest='command', required=True)
    load = commands.add_parser('import-manifest')
    load.add_argument('path', type=Path)
    load.add_argument('--allow-folder', action='append', required=True)
    search = commands.add_parser('search')
    search.add_argument('--query', default='')
    search.add_argument('--profile', choices=['personal', 'business'], default='personal')
    commands.add_parser('similar')
    commands.add_parser('candidates')
    report = commands.add_parser('report')
    report.add_argument('--months', type=int, choices=range(4, 121), metavar='MONTHS', default=5)
    protect = commands.add_parser('protect')
    protect.add_argument('device')
    protect.add_argument('volume')
    protect.add_argument('media_id')
    notes = commands.add_parser('review')
    notes.add_argument('device')
    notes.add_argument('volume')
    notes.add_argument('media_id')
    notes.add_argument('revision')
    notes.add_argument('--decision', choices=['pending', 'keep', 'unwanted', 'later'], required=True)
    notes.add_argument('--tags')
    notes.add_argument('--description')
    notes.add_argument('--active', action='store_true', default=None)
    notes.add_argument('--offline', action='store_true', default=None)
    notes.add_argument('--unsupported', action='store_true', default=None)
    evidence = commands.add_parser('record-backup-evidence')
    evidence.add_argument('device')
    evidence.add_argument('volume')
    evidence.add_argument('media_id')
    evidence.add_argument('revision')
    evidence.add_argument('--account', required=True)
    evidence.add_argument('--verified-on', required=True)
    evidence.add_argument('--quality', required=True)
    evidence.add_argument('--viewed', action='store_true', required=True)
    revoke = commands.add_parser('revoke')
    revoke.add_argument('device')
    analyse = commands.add_parser('analyse-preview')
    analyse.add_argument('path', type=Path)
    describe = commands.add_parser('describe-preview')
    describe.add_argument('path', type=Path)
    bundle = commands.add_parser('import-bundle')
    bundle.add_argument('path', type=Path)
    stage = commands.add_parser('stage-original')
    stage.add_argument('path', type=Path)
    stage.add_argument('--sha256', required=True)
    commands.add_parser('clear-expired-previews')
    commands.add_parser('backup-metadata')
    verify = commands.add_parser('verify-backup')
    verify.add_argument('path', type=Path)
    recover = commands.add_parser('recover-copy')
    recover.add_argument('path', type=Path)
    args = parser.parse_args()
    catalogue = (None if args.command in ('verify-backup', 'backup-metadata', 'recover-copy', 'clear-expired-previews',
                                          'analyse-preview', 'describe-preview', 'stage-original')
                 else Catalogue(args.db))
    if args.command == 'import-manifest':
        manifest = json.loads(args.path.read_text(encoding='utf-8-sig'))
        result = {'accepted': catalogue.ingest(manifest['device'], manifest['volume'],
                  manifest['items'], set(args.allow_folder), manifest.get('scan_id'))}
    elif args.command == 'search':
        result = catalogue.search(args.query, args.profile)
    elif args.command == 'similar':
        from .analysis import similar_previews
        result = {'pairs': similar_previews(catalogue.search(limit=300), catalogue),
                  'note': 'Visual similarity of previews does not establish duplicate originals.'}
    elif args.command == 'candidates':
        from .analysis import technical_candidates
        result = {'items': technical_candidates(catalogue.search(limit=100), catalogue),
                  'note': 'Technical suggestions only. No automatic transfer or deletion.'}
    elif args.command == 'report':
        result = catalogue.archive_report(months=args.months)
    elif args.command == 'protect':
        catalogue.set_protected(args.device, args.volume, args.media_id, True)
        result = {'protected': True}
    elif args.command == 'review':
        catalogue.update_notes(args.device, args.volume, args.media_id, args.revision,
                               tags=args.tags, description=args.description, review=args.decision,
                               active=args.active, offline=args.offline, unsupported=args.unsupported)
        result = {'recorded': True}
    elif args.command == 'record-backup-evidence':
        catalogue.record_evidence(args.device, args.volume, args.media_id, args.revision,
                                  {'account': args.account, 'verified_on': args.verified_on,
                                   'quality': args.quality, 'viewed': args.viewed})
        result = {'recorded': True}
    elif args.command == 'revoke':
        catalogue.revoke_device(args.device)
        result = {'revoked': True}
    elif args.command == 'analyse-preview':
        from .analysis import analyse_preview
        result = analyse_preview(args.path)
    elif args.command == 'describe-preview':
        from .analysis import describe_preview
        result = describe_preview(args.path, args.db.parent.parent / '.Temporary' / 'Previews')
    elif args.command == 'import-bundle':
        from .bundle import import_bundle
        result = import_bundle(catalogue, args.path, args.db.parent.parent / '.Temporary' / 'Previews')
    elif args.command == 'stage-original':
        from .transfer import stage_original
        result = stage_original(args.path, args.sha256, args.db.parent.parent / '.Temporary' / 'Transfers')
    elif args.command == 'clear-expired-previews':
        from .cache import clear_expired
        result = {'removed': clear_expired(args.db.parent.parent / '.Temporary' / 'Previews')}
    elif args.command == 'backup-metadata':
        from .backup import create_backup
        result = create_backup(args.db.parent.parent)
    elif args.command == 'verify-backup':
        from .backup import verify_backup
        result = verify_backup(args.path)
    else:
        from .backup import recover_copy
        result = recover_copy(args.db.parent.parent, args.path)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
