"""Check A using only disposable synthetic catalogue entries."""
import tempfile
import re
import shutil
import subprocess
import sqlite3
from datetime import date
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from .catalogue import Catalogue
from .dashboard import make_router
from .maintenance import run_once
from .backup import create_backup, verify_backup, recover_copy


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        catalogue_path = root / 'Phone Media' / 'Metadata' / 'catalogue.sqlite'
        catalogue_path.parent.mkdir(parents=True)
        db = sqlite3.connect(catalogue_path)
        db.execute('CREATE TABLE legacy_marker (value TEXT)')
        db.execute("INSERT INTO legacy_marker VALUES('preserved')")
        db.commit()
        db.close()
        c = Catalogue(catalogue_path)
        backup = next((catalogue_path.parent / 'Backups').glob('catalogue-before-v1-*.sqlite'))
        db = sqlite3.connect(backup)
        assert db.execute('SELECT value FROM legacy_marker').fetchone()[0] == 'preserved'
        db.close()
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
        c.set_usage('test', 'local', 'camera', '1', 'business', 'used')
        assert [item['media_id'] for item in c.search(profile='business', usage='used')] == ['camera']
        assert not c.search(profile='personal', usage='used')
        c.set_event('test', 'local', 'camera', '1', 'Test event')
        assert [item['media_id'] for item in c.search('Test event')] == ['camera']
        snapshot = create_backup(root / 'Phone Media')
        assert verify_backup(snapshot['path'])['valid']
        recovered = recover_copy(root / 'Phone Media', snapshot['path'])
        assert not recovered['live_data_changed']
        recovered_db = sqlite3.connect(Path(recovered['path']) / 'catalogue.sqlite')
        assert recovered_db.execute("SELECT value FROM legacy_marker").fetchone()[0] == 'preserved'
        recovered_db.close()
        assert run_once(root, date(2026, 12, 19))['weekly_report_created']
        assert not run_once(root, date(2026, 12, 19))['weekly_report_created']
        app = FastAPI()
        app.include_router(make_router(root))
        client = TestClient(app)
        page = client.get('/phone-media')
        assert page.status_code == 200
        if shutil.which('node'):
            script = re.search(r'<script>(.*?)</script>', page.text, re.DOTALL).group(1)
            subprocess.run(['node', '--check'], input=script, text=True, encoding='utf-8',
                           capture_output=True, check=True, timeout=10)
        token = re.search(r"const token='([^']+)'", page.text).group(1)
        payload = {'device': 'test', 'volume': 'local', 'media_id': 'camera',
                   'revision': '1', 'decision': 'later'}
        assert client.post('/phone-media/review', json=payload).status_code == 403
        assert client.post('/phone-media/editor/approve', json={
            'job_id': '00000000-0000-0000-0000-000000000000',
            'preview_sha256': '0' * 64}).status_code == 403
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
        c.ingest('pages', 'local', [item(str(i), 'Camera') for i in range(102)], {'Camera'})
        assert len(c.search(limit=100)) == 100
        assert len(c.search(limit=100, offset=100)) == 2
    print('Check A passed')


if __name__ == '__main__':
    run()
