"""Bounded, device-scoped requests for phone-initiated preview scans."""
import re
import json
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

SCAN_FOLDERS = ('Camera', 'Screenshots', 'Downloads', 'Messaging', 'Other')

class RemoteWork:
    def __init__(self, root):
        folder = Path(root).resolve() / 'Metadata' / 'Pairing'
        folder.mkdir(parents=True, exist_ok=True)
        if not folder.resolve().is_relative_to(Path(root).resolve()):
            raise ValueError('Invalid work directory')
        self.path = folder / 'remote-work.sqlite'
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS requests (
                id TEXT PRIMARY KEY, device TEXT NOT NULL, expires INTEGER NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0)''')
            db.execute('''CREATE TABLE IF NOT EXISTS device_checks (
                device TEXT PRIMARY KEY, checked_at INTEGER NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS request_assets (
                request_id TEXT PRIMARY KEY, asset_id TEXT NOT NULL, revision TEXT NOT NULL,
                size INTEGER NOT NULL)''')
            db.execute('''CREATE TABLE IF NOT EXISTS all_folder_requests (
                id TEXT PRIMARY KEY, device TEXT NOT NULL, expires INTEGER NOT NULL,
                completed INTEGER NOT NULL DEFAULT 0, folders TEXT NOT NULL)''')

    def enqueue_scan(self, device, scope='camera', folders=None):
        if not re.fullmatch(r'[a-f0-9-]{36}', device):
            raise ValueError('Invalid device')
        if scope not in ('camera', 'all'):
            raise ValueError('Invalid scan scope')
        if scope == 'all':
            if not isinstance(folders, list) or not 1 <= len(folders) <= len(SCAN_FOLDERS) or any(folder not in SCAN_FOLDERS for folder in folders):
                raise ValueError('Choose at least one permitted folder category')
            folders = [folder for folder in SCAN_FOLDERS if folder in folders]
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM all_folder_requests WHERE expires < ?', (now,))
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE expires < ?)', (now,))
            db.execute('DELETE FROM requests WHERE expires < ?', (now,))
            if scope == 'all':
                existing = db.execute('SELECT id,folders FROM all_folder_requests WHERE device=? AND completed=0', (device,)).fetchone()
                if existing and json.loads(existing[1]) != folders:
                    raise ValueError('Cancel the existing folder scan first')
            else:
                existing = db.execute('''SELECT r.id FROM requests r LEFT JOIN request_assets a ON a.request_id=r.id
                    WHERE r.device=? AND r.completed=0 AND a.request_id IS NULL''', (device,)).fetchone()
            if existing:
                return existing[0]
            if db.execute('''SELECT (SELECT COUNT(*) FROM requests WHERE device=? AND completed=0) +
                (SELECT COUNT(*) FROM all_folder_requests WHERE device=? AND completed=0)''', (device, device)).fetchone()[0] >= 10:
                raise ValueError('Too many pending requests')
            work_id = str(uuid.uuid4())
            if scope == 'all':
                db.execute('INSERT INTO all_folder_requests(id,device,expires,folders) VALUES(?,?,?,?)',
                           (work_id, device, now + 3600, json.dumps(folders)))
            else:
                db.execute('INSERT INTO requests(id,device,expires) VALUES(?,?,?)', (work_id, device, now + 3600))
            return work_id

    def enqueue_preview(self, device, asset_id, revision, size):
        if (not re.fullmatch(r'[a-f0-9-]{36}', device) or
                not re.fullmatch(r'[a-f0-9]{64}', asset_id) or not revision or len(revision) > 200 or
                not isinstance(size, int) or not 0 < size <= 2_000_000_000):
            raise ValueError('Invalid preview request')
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM all_folder_requests WHERE expires < ?', (now,))
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE expires < ?)', (now,))
            db.execute('DELETE FROM requests WHERE expires < ?', (now,))
            existing = db.execute('''SELECT r.id FROM requests r JOIN request_assets a ON a.request_id=r.id
                WHERE r.device=? AND r.completed=0 AND a.asset_id=? AND a.revision=? AND a.size=?''',
                (device, asset_id, revision, size)).fetchone()
            if existing:
                return existing[0]
            if db.execute('''SELECT (SELECT COUNT(*) FROM requests WHERE device=? AND completed=0) +
                (SELECT COUNT(*) FROM all_folder_requests WHERE device=? AND completed=0)''', (device, device)).fetchone()[0] >= 10:
                raise ValueError('Too many pending requests')
            work_id = str(uuid.uuid4())
            db.execute('INSERT INTO requests(id,device,expires) VALUES(?,?,?)', (work_id, device, now + 3600))
            db.execute('INSERT INTO request_assets VALUES(?,?,?,?)', (work_id, asset_id, revision, size))
            return work_id

    def pending(self, device, supports_all=False):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('''INSERT INTO device_checks(device,checked_at) VALUES(?,?)
                          ON CONFLICT(device) DO UPDATE SET checked_at=excluded.checked_at''',
                       (device, int(time.time())))
            row = db.execute('''SELECT id,asset_id,revision,size,action,folders FROM (
                SELECT r.id,a.asset_id,a.revision,a.size,NULL AS action,NULL AS folders,r.expires AS expires FROM requests r
                LEFT JOIN request_assets a ON a.request_id=r.id WHERE r.device=? AND r.completed=0 AND r.expires>=?
                UNION ALL SELECT s.id,NULL,NULL,NULL,'scan_all',s.folders,s.expires FROM all_folder_requests s
                WHERE s.device=? AND s.completed=0 AND s.expires>=? AND ?=1)
                ORDER BY expires,id LIMIT 1''', (device, int(time.time()), device, int(time.time()), int(supports_all))).fetchone()
            if not row:
                return None
            if row[1] is None:
                if row[4] == 'scan_all':
                    return {'id': row[0], 'action': 'scan_all', 'folders': json.loads(row[5])}
                return {'id': row[0], 'action': row[4] or 'scan_camera'}
            return {'id': row[0], 'action': 'preview_item', 'asset_id': row[1], 'revision': row[2], 'size': row[3]}

    def complete(self, device, work_id):
        if not re.fullmatch(r'[a-f0-9-]{36}', work_id):
            raise ValueError('Invalid request')
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            result = db.execute('''UPDATE requests SET completed=1 WHERE id=? AND device=?
                                   AND expires>=?''', (work_id, device, int(time.time())))
            if not result.rowcount:
                result = db.execute('''UPDATE all_folder_requests SET completed=1 WHERE id=? AND device=?
                                       AND expires>=?''', (work_id, device, int(time.time())))
            if not result.rowcount:
                raise ValueError('Request unavailable')

    def clear_device(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('DELETE FROM all_folder_requests WHERE device=?', (device,))
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE device=?)', (device,))
            db.execute('DELETE FROM requests WHERE device=?', (device,))
            db.execute('DELETE FROM device_checks WHERE device=?', (device,))

    def cancel_pending(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('DELETE FROM all_folder_requests WHERE device=? AND completed=0', (device,))
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE device=? AND completed=0)', (device,))
            db.execute('DELETE FROM requests WHERE device=? AND completed=0', (device,))

    def last_check(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            row = db.execute('SELECT checked_at FROM device_checks WHERE device=?', (device,)).fetchone()
            return row[0] if row else None

    def counts(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db:
            row = db.execute('''SELECT
                COALESCE(SUM(CASE WHEN completed=0 AND expires>=? THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN completed=1 THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN completed=0 AND expires<? THEN 1 ELSE 0 END),0)
                FROM (SELECT completed,expires FROM requests WHERE device=? UNION ALL
                      SELECT completed,expires FROM all_folder_requests WHERE device=?)''',
                (int(time.time()), int(time.time()), device, device)).fetchone()
            return {'pending': row[0], 'completed': row[1], 'expired': row[2]}
