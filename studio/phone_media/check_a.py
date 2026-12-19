"""Check A using only disposable synthetic catalogue entries."""
import tempfile
from datetime import date
from pathlib import Path
from .catalogue import Catalogue


def run():
    with tempfile.TemporaryDirectory() as tmp:
        c = Catalogue(Path(tmp) / 'catalogue.sqlite')
        def item(i, folder):
            return {'id': i, 'revision': '1', 'folder': folder, 'name': i,
                    'captured': '2020-01-01', 'size': 12}
        c.ingest('test', 'local', [item('camera', 'Camera'), item('other', 'Other'),
                 item('protected', 'Camera'), item('excluded', 'Private')], {'Camera', 'Other'}, 'scan1')
        c.set_protected('test', 'local', 'protected', True)
        for name in ('camera', 'other'):
            c.update_notes('test', 'local', name, '1', review='keep')
        report = {x['media_id']: x['reason'] for x in c.archive_report(date(2026, 12, 19))['items']}
        assert report == {'camera': 'verify existing Camera backup',
                          'other': 'other folder backup unverified', 'protected': 'protected'}
        try:
            c.search(profile='entertainment')
        except PermissionError:
            pass
        else:
            raise AssertionError('Entertainment access must be denied')
        c.revoke_device('test')
        assert not c.search()
    print('Check A passed')


if __name__ == '__main__':
    run()
