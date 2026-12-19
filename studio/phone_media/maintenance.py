"""Opt-in local cache cleanup and weekly storage reports."""
import argparse
import json
import os
import tempfile
import time
from datetime import date
from pathlib import Path
from .cache import clear_expired
from .catalogue import Catalogue


def run_once(content_root, today=None):
    today = today or date.today()
    content = Path(content_root).resolve()
    root = (content / 'Phone Media').resolve()
    if not root.is_relative_to(content):
        raise ValueError('Phone Media folder is outside the content root')
    removed = clear_expired(root / '.Temporary' / 'Previews')
    year, week, _ = today.isocalendar()
    reports = root / 'Metadata' / 'Reports'
    reports.mkdir(parents=True, exist_ok=True)
    if not reports.resolve().is_relative_to(root):
        raise ValueError('Reports folder is outside Phone Media')
    report_path = reports / f'weekly-{year}-{week:02d}.json'
    created = False
    if not report_path.exists():
        report = Catalogue(root / 'Metadata' / 'catalogue.sqlite').archive_report(today=today)
        fd, name = tempfile.mkstemp(prefix='weekly-', suffix='.tmp', dir=reports)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as output:
                json.dump(report, output, ensure_ascii=False, indent=2)
            try:
                os.link(name, report_path)
                created = True
            except FileExistsError:
                pass
            except OSError:
                # On Windows, rename does not replace an existing destination.
                if os.name != 'nt':
                    raise
                try:
                    os.rename(name, report_path)
                    created = True
                except FileExistsError:
                    pass
        finally:
            Path(name).unlink(missing_ok=True)
    return {'expired_previews_removed': removed, 'weekly_report_created': created}


def main():
    parser = argparse.ArgumentParser(description='Local phone media maintenance')
    parser.add_argument('--content-root', type=Path, default=Path(
        os.environ.get('STUDIO_CONTENT_ROOT', r'D:\Social Contents')))
    parser.add_argument('--watch', action='store_true', help='Run daily until stopped')
    args = parser.parse_args()
    while True:
        print(json.dumps(run_once(args.content_root)), flush=True)
        if not args.watch:
            break
        time.sleep(24 * 60 * 60)


if __name__ == '__main__':
    main()
