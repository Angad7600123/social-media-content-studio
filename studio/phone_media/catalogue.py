"""Local metadata catalogue and conservative storage recommendations."""
import calendar
import sqlite3
import json
import hashlib
from contextlib import contextmanager
from datetime import date
from pathlib import Path


class Catalogue:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS assets (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, folder TEXT NOT NULL, name TEXT NOT NULL,
                    captured TEXT, size INTEGER NOT NULL, protected INTEGER NOT NULL DEFAULT 0,
                    available INTEGER NOT NULL DEFAULT 1, backup TEXT NOT NULL DEFAULT 'unverified',
                    PRIMARY KEY(device, volume, media_id)
                );
                CREATE INDEX IF NOT EXISTS assets_captured ON assets(captured);
                CREATE TABLE IF NOT EXISTS notes (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, tags TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '', review TEXT NOT NULL DEFAULT 'pending',
                    active INTEGER NOT NULL DEFAULT 0, offline INTEGER NOT NULL DEFAULT 0,
                    unsupported INTEGER NOT NULL DEFAULT 0, evidence TEXT,
                    PRIMARY KEY(device, volume, media_id)
                );
                CREATE TABLE IF NOT EXISTS scans (
                    scan_id TEXT PRIMARY KEY, digest TEXT NOT NULL, accepted INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS frames (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sample_time REAL NOT NULL, path TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision,sample_time)
                );
                CREATE TABLE IF NOT EXISTS asset_details (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, mime TEXT NOT NULL DEFAULT '', duration REAL,
                    sampling_limited INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(device,volume,media_id)
                );
            """)

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, device, volume, items, allowed_folders, scan_id=None):
        """Accept only permitted metadata. Never reads or writes phone files."""
        if not device or not volume or len(items) > 5000:
            raise ValueError('Invalid manifest')
        digest = hashlib.sha256(json.dumps([device, volume, items, sorted(allowed_folders)],
                                           sort_keys=True).encode()).hexdigest()
        count = 0
        with self.connect() as db:
            if scan_id:
                prior = db.execute('SELECT digest,accepted FROM scans WHERE scan_id=?', (scan_id,)).fetchone()
                if prior:
                    if prior['digest'] != digest:
                        raise ValueError('Scan identifier already used')
                    return prior['accepted']
            for item in items:
                if item['folder'] not in allowed_folders:
                    continue
                if int(item['size']) < 0:
                    raise ValueError('Invalid size')
                db.execute("""
                    INSERT INTO assets(device,volume,media_id,revision,folder,name,captured,size)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(device,volume,media_id) DO UPDATE SET
                      backup=CASE WHEN assets.revision != excluded.revision
                                  THEN 'unverified' ELSE assets.backup END,
                      revision=excluded.revision, folder=excluded.folder,
                      name=excluded.name, captured=excluded.captured,
                      size=excluded.size, available=1
                """, (device, volume, str(item['id']), str(item['revision']),
                      item['folder'], item['name'], item.get('captured'), int(item['size'])))
                db.execute("""
                    INSERT INTO notes(device,volume,media_id,revision) VALUES(?,?,?,?)
                    ON CONFLICT(device,volume,media_id) DO UPDATE SET
                      evidence=CASE WHEN notes.revision != excluded.revision THEN NULL ELSE notes.evidence END,
                      tags=CASE WHEN notes.revision != excluded.revision THEN '' ELSE notes.tags END,
                      description=CASE WHEN notes.revision != excluded.revision THEN '' ELSE notes.description END,
                      review=CASE WHEN notes.revision != excluded.revision THEN 'pending' ELSE notes.review END,
                      revision=excluded.revision
                """, (device, volume, str(item['id']), str(item['revision'])))
                db.execute('DELETE FROM frames WHERE device=? AND volume=? AND media_id=? AND revision!=?',
                           (device, volume, str(item['id']), str(item['revision'])))
                duration = item.get('duration_seconds')
                if duration is not None:
                    duration = float(duration)
                    if not __import__('math').isfinite(duration) or duration < 0:
                        raise ValueError('Invalid duration')
                db.execute('''INSERT INTO asset_details VALUES(?,?,?,?,?,?,?)
                    ON CONFLICT(device,volume,media_id) DO UPDATE SET revision=excluded.revision,
                    mime=excluded.mime,duration=excluded.duration,sampling_limited=excluded.sampling_limited''',
                    (device, volume, str(item['id']), str(item['revision']),
                     str(item.get('mime', ''))[:200], duration, int(bool(item.get('sampling_limited', False)))))
                count += 1
            if scan_id:
                db.execute('INSERT INTO scans VALUES(?,?,?)', (scan_id, digest, count))
        return count

    def add_frame(self, device, volume, media_id, revision, sample_time, path):
        with self.connect() as db:
            found = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=?
                AND media_id=? AND revision=? AND available=1''',
                (device, volume, str(media_id), str(revision))).fetchone()
            if not found:
                raise ValueError('Asset revision unavailable')
            db.execute('INSERT OR REPLACE INTO frames VALUES (?,?,?,?,?,?)',
                       (device, volume, str(media_id), str(revision), float(sample_time), str(path)))

    def frames(self, device, volume, media_id):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT f.sample_time,f.path FROM frames f
                JOIN assets a ON f.device=a.device AND f.volume=a.volume AND f.media_id=a.media_id
                AND f.revision=a.revision WHERE a.available=1 AND f.device=? AND f.volume=?
                AND f.media_id=? ORDER BY f.sample_time''', (device, volume, str(media_id)))]

    def set_protected(self, device, volume, media_id, protected):
        with self.connect() as db:
            cur = db.execute('UPDATE assets SET protected=? WHERE device=? AND volume=? AND media_id=?',
                             (int(protected), device, volume, str(media_id)))
            if not cur.rowcount:
                raise KeyError(media_id)

    def review_item(self, device, volume, media_id, revision, decision):
        if decision not in ('keep', 'protect', 'unwanted', 'later'):
            raise ValueError('Invalid decision')
        with self.connect() as db:
            asset = db.execute('''SELECT protected FROM assets WHERE device=? AND volume=?
                AND media_id=? AND revision=? AND available=1''',
                (device, volume, str(media_id), str(revision))).fetchone()
            if asset is None:
                raise ValueError('Asset changed or unavailable')
            if asset['protected'] and decision == 'unwanted':
                raise ValueError('Protected items cannot be marked unwanted')
            if decision == 'protect':
                db.execute('UPDATE assets SET protected=1 WHERE device=? AND volume=? AND media_id=?',
                           (device, volume, str(media_id)))
            else:
                db.execute('''UPDATE notes SET review=? WHERE device=? AND volume=? AND media_id=? AND revision=?''',
                           (decision, device, volume, str(media_id), str(revision)))

    def set_description(self, device, volume, media_id, revision, description):
        with self.connect() as db:
            cur = db.execute('''UPDATE notes SET description=? WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND EXISTS (SELECT 1 FROM assets a WHERE a.device=notes.device AND
                a.volume=notes.volume AND a.media_id=notes.media_id AND a.revision=notes.revision AND a.available=1)''',
                (description[:10000], device, volume, str(media_id), str(revision)))
            if not cur.rowcount:
                raise ValueError('Asset changed or unavailable')

    def revoke_device(self, device):
        with self.connect() as db:
            db.execute('UPDATE assets SET available=0 WHERE device=?', (device,))

    def search(self, query='', profile='personal', limit=100):
        if profile not in ('personal', 'business'):
            raise PermissionError('Phone media unavailable for this profile')
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                '''SELECT a.*,n.tags,n.description,n.review,d.mime,d.duration,d.sampling_limited
                   FROM assets a LEFT JOIN notes n
                   ON a.device=n.device AND a.volume=n.volume AND a.media_id=n.media_id
                   LEFT JOIN asset_details d ON a.device=d.device AND a.volume=d.volume
                     AND a.media_id=d.media_id AND a.revision=d.revision
                   WHERE a.available=1 AND (a.name LIKE ? OR a.folder LIKE ?
                   OR n.tags LIKE ? OR n.description LIKE ?) ORDER BY a.captured DESC LIMIT ?''',
                ('%' + query + '%',) * 4 + (min(max(limit, 1), 500),))]

    def update_notes(self, device, volume, media_id, revision, *, tags=None, description=None,
                     review='pending', active=None, offline=None, unsupported=None):
        if review not in ('pending', 'keep', 'unwanted', 'later'):
            raise ValueError('Invalid review status')
        with self.connect() as db:
            cur = db.execute('''UPDATE notes SET tags=COALESCE(?,tags),description=COALESCE(?,description),
                review=?,active=COALESCE(?,active),offline=COALESCE(?,offline),unsupported=COALESCE(?,unsupported)
                WHERE device=? AND volume=? AND media_id=? AND revision=?''',
                (tags[:2000] if tags is not None else None,
                 description[:10000] if description is not None else None, review,
                 int(active) if active is not None else None,
                 int(offline) if offline is not None else None,
                 int(unsupported) if unsupported is not None else None,
                 device, volume, str(media_id), str(revision)))
            if not cur.rowcount:
                raise ValueError('Asset revision unavailable')

    def record_evidence(self, device, volume, media_id, revision, evidence):
        required = ('account', 'verified_on', 'quality', 'viewed')
        if any(not evidence.get(k) for k in required):
            raise ValueError('Evidence requires account, date, quality and viewing')
        date.fromisoformat(evidence['verified_on'])
        with self.connect() as db:
            cur = db.execute('''UPDATE notes SET evidence=?
                WHERE device=? AND volume=? AND media_id=? AND revision=?''',
                (json.dumps(evidence), device, volume, str(media_id), str(revision)))
            if not cur.rowcount:
                raise ValueError('Asset revision unavailable')

    def archive_report(self, today=None, months=5):
        if months not in (4, 5):
            raise ValueError('Choose four or five months')
        today = today or date.today()
        month_index = today.year * 12 + today.month - 1 - months
        year, month0 = divmod(month_index, 12)
        cutoff = date(year, month0 + 1, min(today.day, calendar.monthrange(year, month0 + 1)[1]))
        output = []
        with self.connect() as db:
            for row in db.execute('''SELECT a.*,n.review,n.active,n.offline,n.unsupported,n.evidence
                FROM assets a LEFT JOIN notes n ON a.device=n.device AND a.volume=n.volume
                AND a.media_id=n.media_id'''):
                item = dict(row)
                try:
                    captured = date.fromisoformat(item['captured'])
                except (TypeError, ValueError):
                    captured = None
                if not item['available']:
                    reason = 'unavailable'
                elif item['protected']:
                    reason = 'protected'
                elif item['active'] or item['offline'] or item['unsupported']:
                    reason = 'held for project, offline access or unsupported media'
                elif item['review'] in ('pending', 'later') or item['review'] is None:
                    reason = 'review pending'
                elif captured is None or captured > today:
                    reason = 'uncertain date'
                elif captured >= cutoff:
                    reason = 'not older than cutoff'
                elif item['folder'].casefold() == 'camera':
                    reason = 'backup evidence recorded' if item['evidence'] else 'verify existing Camera backup'
                else:
                    reason = 'backup evidence recorded' if item['evidence'] else 'other folder backup unverified'
                output.append({'device': item['device'], 'volume': item['volume'],
                               'media_id': item['media_id'], 'size': item['size'], 'reason': reason})
        return {'cutoff': cutoff.isoformat(), 'items': output}
