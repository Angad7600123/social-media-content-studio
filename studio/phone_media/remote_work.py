"""Bounded, device-scoped requests for phone-initiated preview scans."""
import re
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path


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

    def enqueue_scan(self, device):
        if not re.fullmatch(r'[a-f0-9-]{36}', device):
            raise ValueError('Invalid device')
        now = int(time.time())
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE expires < ?)', (now,))
            db.execute('DELETE FROM requests WHERE expires < ?', (now,))
            existing = db.execute('''SELECT r.id FROM requests r LEFT JOIN request_assets a ON a.request_id=r.id
                                     WHERE r.device=? AND r.completed=0 AND a.request_id IS NULL''', (device,)).fetchone()
            if existing:
                return existing[0]
            work_id = str(uuid.uuid4())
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
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE expires < ?)', (now,))
            db.execute('DELETE FROM requests WHERE expires < ?', (now,))
            existing = db.execute('''SELECT r.id FROM requests r JOIN request_assets a ON a.request_id=r.id
                WHERE r.device=? AND r.completed=0 AND a.asset_id=? AND a.revision=? AND a.size=?''',
                (device, asset_id, revision, size)).fetchone()
            if existing:
                return existing[0]
            if db.execute('SELECT COUNT(*) FROM requests WHERE device=? AND completed=0', (device,)).fetchone()[0] >= 10:
                raise ValueError('Too many pending requests')
            work_id = str(uuid.uuid4())
            db.execute('INSERT INTO requests(id,device,expires) VALUES(?,?,?)', (work_id, device, now + 3600))
            db.execute('INSERT INTO request_assets VALUES(?,?,?,?)', (work_id, asset_id, revision, size))
            return work_id

    def pending(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('''INSERT INTO device_checks(device,checked_at) VALUES(?,?)
                          ON CONFLICT(device) DO UPDATE SET checked_at=excluded.checked_at''',
                       (device, int(time.time())))
            row = db.execute('''SELECT r.id,a.asset_id,a.revision,a.size FROM requests r
                LEFT JOIN request_assets a ON a.request_id=r.id WHERE r.device=? AND r.completed=0 AND r.expires>=?
                ORDER BY r.expires,r.rowid LIMIT 1''', (device, int(time.time()))).fetchone()
            if not row:
                return None
            if row[1] is None:
                return {'id': row[0], 'action': 'scan_camera'}
            return {'id': row[0], 'action': 'preview_item', 'asset_id': row[1], 'revision': row[2], 'size': row[3]}

    def complete(self, device, work_id):
        if not re.fullmatch(r'[a-f0-9-]{36}', work_id):
            raise ValueError('Invalid request')
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            result = db.execute('''UPDATE requests SET completed=1 WHERE id=? AND device=?
                                   AND expires>=?''', (work_id, device, int(time.time())))
            if not result.rowcount:
                raise ValueError('Request unavailable')

    def clear_device(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
            db.execute('DELETE FROM request_assets WHERE request_id IN (SELECT id FROM requests WHERE device=?)', (device,))
            db.execute('DELETE FROM requests WHERE device=?', (device,))
            db.execute('DELETE FROM device_checks WHERE device=?', (device,))

    def cancel_pending(self, device):
        with closing(sqlite3.connect(self.path, timeout=10)) as db, db:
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
                FROM requests WHERE device=?''', (int(time.time()), int(time.time()), device)).fetchone()
            return {'pending': row[0], 'completed': row[1], 'expired': row[2]}
