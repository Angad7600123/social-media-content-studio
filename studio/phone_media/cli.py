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
    report = commands.add_parser('report')
    report.add_argument('--months', type=int, choices=[4, 5], default=5)
    protect = commands.add_parser('protect')
    protect.add_argument('device')
    protect.add_argument('volume')
    protect.add_argument('media_id')
    revoke = commands.add_parser('revoke')
    revoke.add_argument('device')
    analyse = commands.add_parser('analyse-preview')
    analyse.add_argument('path', type=Path)
    bundle = commands.add_parser('import-bundle')
    bundle.add_argument('path', type=Path)
    stage = commands.add_parser('stage-original')
    stage.add_argument('path', type=Path)
    stage.add_argument('--sha256', required=True)
    commands.add_parser('clear-expired-previews')
    args = parser.parse_args()
    catalogue = Catalogue(args.db)
    if args.command == 'import-manifest':
        manifest = json.loads(args.path.read_text(encoding='utf-8-sig'))
        result = {'accepted': catalogue.ingest(manifest['device'], manifest['volume'],
                  manifest['items'], set(args.allow_folder), manifest.get('scan_id'))}
    elif args.command == 'search':
        result = catalogue.search(args.query, args.profile)
    elif args.command == 'report':
        result = catalogue.archive_report(months=args.months)
    elif args.command == 'protect':
        catalogue.set_protected(args.device, args.volume, args.media_id, True)
        result = {'protected': True}
    elif args.command == 'revoke':
        catalogue.revoke_device(args.device)
        result = {'revoked': True}
    elif args.command == 'analyse-preview':
        from .analysis import analyse_preview
        result = analyse_preview(args.path)
    elif args.command == 'import-bundle':
        from .bundle import import_bundle
        result = import_bundle(catalogue, args.path, args.db.parent.parent / '.Temporary' / 'Previews')
    elif args.command == 'stage-original':
        from .transfer import stage_original
        result = stage_original(args.path, args.sha256, args.db.parent.parent / '.Temporary' / 'Transfers')
    else:
        from .cache import clear_expired
        result = {'removed': clear_expired(args.db.parent.parent / '.Temporary' / 'Previews')}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
