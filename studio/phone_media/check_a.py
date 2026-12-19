"""Check A using only disposable synthetic catalogue entries."""
import tempfile
import re
from datetime import date
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from .catalogue import Catalogue
from .dashboard import make_router


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        c = Catalogue(root / 'Phone Media' / 'Metadata' / 'catalogue.sqlite')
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
        app = FastAPI()
        app.include_router(make_router(root))
        client = TestClient(app)
        page = client.get('/phone-media')
        assert page.status_code == 200
        token = re.search(r"const token='([^']+)'", page.text).group(1)
        payload = {'device': 'test', 'volume': 'local', 'media_id': 'camera',
                   'revision': '1', 'decision': 'later'}
        assert client.post('/phone-media/review', json=payload).status_code == 403
        assert client.post('/phone-media/review', json=payload, headers={
            'Origin': 'http://127.0.0.1:8765', 'X-Phone-Token': token}).status_code == 200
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
