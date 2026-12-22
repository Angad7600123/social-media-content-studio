"""Local metadata catalogue and conservative storage recommendations."""
import calendar
import sqlite3
import json
import hashlib
import uuid
from contextlib import contextmanager
from datetime import date
from pathlib import Path


class Catalogue:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        existed = self.path.is_file()
        with self.connect() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if version > 1:
                raise RuntimeError('Phone catalogue was created by a newer version')
            if existed and version == 0:
                backups = self.path.parent / 'Backups'
                backups.mkdir(parents=True, exist_ok=True)
                if not backups.resolve().is_relative_to(self.path.parent.resolve()):
                    raise ValueError('Catalogue backup folder is outside metadata')
                destination = backups / ('catalogue-before-v1-' + uuid.uuid4().hex + '.sqlite')
                backup = sqlite3.connect(destination)
                try:
                    db.backup(backup)
                finally:
                    backup.close()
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
                CREATE TABLE IF NOT EXISTS original_transfers (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sha256 TEXT NOT NULL, staged_path TEXT NOT NULL,
                    transferred_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS studio_links (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sha256 TEXT NOT NULL, studio_media_id TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS photo_links (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sha256 TEXT NOT NULL, photo_path TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS frame_descriptions (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sample_time REAL NOT NULL,
                    description TEXT NOT NULL, model TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision,sample_time,model)
                );
                CREATE TABLE IF NOT EXISTS candidate_feedback (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, profile TEXT NOT NULL, decision TEXT NOT NULL,
                    tags TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(device,volume,media_id,revision,profile)
                );
                CREATE TABLE IF NOT EXISTS speech_transcripts (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, segments TEXT NOT NULL, search_text TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS capture_times (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, captured_at_ms INTEGER,
                    PRIMARY KEY(device,volume,media_id)
                );
                CREATE TABLE IF NOT EXISTS device_scope (
                    device TEXT PRIMARY KEY, complete INTEGER NOT NULL,
                    reconciled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS asset_hashes (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, sha256 TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS asset_usage (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, profile TEXT NOT NULL, status TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision,profile)
                );
                CREATE TABLE IF NOT EXISTS user_events (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS video_scenes (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, scenes TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS event_members (
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL, event_id TEXT NOT NULL,
                    PRIMARY KEY(device,volume,media_id,revision)
                );
                CREATE TABLE IF NOT EXISTS review_history (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    batch_id TEXT NOT NULL,
                    device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                    revision TEXT NOT NULL,
                    prev_review TEXT NOT NULL, prev_protected INTEGER NOT NULL,
                    new_decision TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """)
            db.execute('PRAGMA user_version=1')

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
                timestamp = item.get('captured_at_ms')
                if timestamp is not None:
                    timestamp = int(timestamp)
                    if timestamp <= 0 or timestamp > 253402300799999:
                        timestamp = None
                db.execute('''INSERT INTO capture_times VALUES(?,?,?,?,?)
                    ON CONFLICT(device,volume,media_id) DO UPDATE SET
                    revision=excluded.revision,captured_at_ms=excluded.captured_at_ms''',
                    (device, volume, str(item['id']), str(item['revision']), timestamp))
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
            rows = [dict(row) for row in db.execute('''SELECT f.sample_time,f.path FROM frames f
                JOIN assets a ON f.device=a.device AND f.volume=a.volume AND f.media_id=a.media_id
                AND f.revision=a.revision WHERE a.available=1 AND f.device=? AND f.volume=?
                AND f.media_id=? ORDER BY f.sample_time''', (device, volume, str(media_id)))]
        return [row for row in rows if not Path(row['path']).is_symlink() and Path(row['path']).is_file()]

    def asset_revision(self, device, volume, media_id, revision):
        with self.connect() as db:
            row = db.execute('''SELECT a.*,d.mime FROM assets a JOIN asset_details d
                ON a.device=d.device AND a.volume=d.volume AND a.media_id=d.media_id
                AND a.revision=d.revision WHERE a.device=? AND a.volume=? AND a.media_id=?
                AND a.revision=? AND a.available=1''', (device, volume, media_id, revision)).fetchone()
            if row is None:
                raise ValueError('Asset changed or unavailable')
            return dict(row)

    def record_transfer(self, device, volume, media_id, revision, sha256, staged_path):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            exists = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=?
                AND media_id=? AND revision=? AND available=1''',
                (device, volume, media_id, revision)).fetchone()
            if not exists:
                raise ValueError('Asset changed or unavailable')
            from .transfer import digest_file
            staged = Path(staged_path)
            if staged.is_symlink() or not staged.is_file() or digest_file(staged) != sha256:
                raise ValueError('Verified staging file is unavailable or changed')
            db.execute('''INSERT INTO original_transfers(device,volume,media_id,revision,sha256,staged_path)
                VALUES(?,?,?,?,?,?) ON CONFLICT(device,volume,media_id,revision) DO UPDATE SET
                sha256=excluded.sha256,staged_path=excluded.staged_path,transferred_at=CURRENT_TIMESTAMP''',
                (device, volume, media_id, revision, sha256, str(staged_path)))

    def get_transfer(self, device, volume, media_id, revision):
        self.asset_revision(device, volume, media_id, revision)
        with self.connect() as db:
            row = db.execute('''SELECT t.*,l.studio_media_id,p.photo_path FROM original_transfers t LEFT JOIN studio_links l
                ON t.device=l.device AND t.volume=l.volume AND t.media_id=l.media_id AND t.revision=l.revision
                LEFT JOIN photo_links p ON t.device=p.device AND t.volume=p.volume
                AND t.media_id=p.media_id AND t.revision=p.revision
                WHERE t.device=? AND t.volume=? AND t.media_id=? AND t.revision=?''',
                (device, volume, media_id, revision)).fetchone()
            if row is None:
                raise ValueError('No verified original transfer')
            return dict(row)

    def exact_matches(self):
        with self.connect() as db:
            rows = db.execute('''SELECT a.name,COALESCE(t.sha256,h.sha256) AS digest FROM assets a
                LEFT JOIN original_transfers t ON a.device=t.device AND a.volume=t.volume
                    AND a.media_id=t.media_id AND a.revision=t.revision
                LEFT JOIN asset_hashes h ON a.device=h.device AND a.volume=h.volume
                    AND a.media_id=h.media_id AND a.revision=h.revision
                WHERE a.available=1 AND COALESCE(t.sha256,h.sha256) IS NOT NULL
                ORDER BY digest,a.name''').fetchall()
        groups = {}
        for row in rows:
            groups.setdefault(row['digest'], []).append(row['name'])
        return [names for names in groups.values() if len(names) > 1]

    def record_original_hashes(self, device, volume, items):
        if not isinstance(items, list) or not 1 <= len(items) <= 50:
            raise ValueError('Choose one to fifty items')
        with self.connect() as db:
            for item in items:
                media_id, revision, digest = item['id'], item['revision'], item['sha256']
                if (not isinstance(media_id, str) or len(media_id) != 64 or
                    not isinstance(revision, str) or len(revision) > 200 or
                    not isinstance(digest, str) or len(digest) != 64 or
                    any(c not in '0123456789abcdef' for c in media_id + digest)):
                    raise ValueError('Invalid hash record')
                exists = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=? AND media_id=?
                    AND revision=? AND available=1''', (device, volume, media_id, revision)).fetchone()
                if not exists:
                    raise ValueError('An asset changed or is unavailable')
                db.execute('INSERT OR REPLACE INTO asset_hashes VALUES(?,?,?,?,?)',
                           (device, volume, media_id, revision, digest))

    def link_studio(self, device, volume, media_id, revision, sha256, studio_media_id):
        self.asset_revision(device, volume, media_id, revision)
        with self.connect() as db:
            current = db.execute('''SELECT sha256 FROM original_transfers WHERE device=? AND volume=?
                AND media_id=? AND revision=?''', (device, volume, media_id, revision)).fetchone()
            if not current or current['sha256'] != sha256:
                raise ValueError('Transfer changed')
            db.execute('''INSERT INTO studio_links VALUES (?,?,?,?,?,?)
                ON CONFLICT(device,volume,media_id,revision) DO UPDATE SET
                sha256=excluded.sha256,studio_media_id=excluded.studio_media_id''',
                (device, volume, media_id, revision, sha256, studio_media_id))

    def link_photo(self, device, volume, media_id, revision, sha256, photo_path):
        self.asset_revision(device, volume, media_id, revision)
        with self.connect() as db:
            current = db.execute('''SELECT sha256 FROM original_transfers WHERE device=? AND volume=?
                AND media_id=? AND revision=?''', (device, volume, media_id, revision)).fetchone()
            if not current or current['sha256'] != sha256:
                raise ValueError('Transfer changed')
            db.execute('''INSERT INTO photo_links VALUES (?,?,?,?,?,?)
                ON CONFLICT(device,volume,media_id,revision) DO UPDATE SET
                sha256=excluded.sha256,photo_path=excluded.photo_path''',
                (device, volume, media_id, revision, sha256, str(photo_path)))

    def staging_is_linked(self, staged_path):
        with self.connect() as db:
            row = db.execute('''SELECT COUNT(*) AS total,
                SUM(CASE WHEN l.studio_media_id IS NULL AND p.photo_path IS NULL THEN 1 ELSE 0 END) AS pending
                FROM original_transfers t LEFT JOIN studio_links l
                ON t.device=l.device AND t.volume=l.volume AND t.media_id=l.media_id AND t.revision=l.revision
                LEFT JOIN photo_links p ON t.device=p.device AND t.volume=p.volume
                    AND t.media_id=p.media_id AND t.revision=p.revision
                WHERE t.staged_path=?''', (str(staged_path),)).fetchone()
            return row['total'] > 0 and row['pending'] == 0

    def cleanup_linked_staging(self, staged_path, staging_root, verify_managed, verify_photo):
        path = Path(staged_path)
        root = Path(staging_root)
        if path.is_symlink() or root.is_symlink():
            raise ValueError('Staging links are not permitted')
        path = path.resolve(strict=True)
        root = root.resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Not a staged original')
        from .transfer import digest_file
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            rows = db.execute('''SELECT t.sha256,l.studio_media_id,p.photo_path FROM original_transfers t
                LEFT JOIN studio_links l ON t.device=l.device AND t.volume=l.volume
                AND t.media_id=l.media_id AND t.revision=l.revision
                LEFT JOIN photo_links p ON t.device=p.device AND t.volume=p.volume
                AND t.media_id=p.media_id AND t.revision=p.revision
                WHERE t.staged_path=?''', (str(path),)).fetchall()
            if not rows or any(not row['studio_media_id'] and not row['photo_path'] for row in rows):
                raise ValueError('A selected item still needs this staging copy')
            checksum = digest_file(path)
            for row in rows:
                managed_hash = (verify_managed(row['studio_media_id']) if row['studio_media_id']
                                else verify_photo(row['photo_path']))
                if checksum != row['sha256'] or managed_hash != checksum:
                    raise ValueError('A staged or managed copy did not verify')
            path.unlink()

    def set_protected(self, device, volume, media_id, protected):
        with self.connect() as db:
            cur = db.execute('UPDATE assets SET protected=? WHERE device=? AND volume=? AND media_id=?',
                             (int(protected), device, volume, str(media_id)))
            if not cur.rowcount:
                raise KeyError(media_id)

    def review_item(self, device, volume, media_id, revision, decision, batch_id=None, record_history=True):
        if decision not in ('keep', 'protect', 'unwanted', 'later'):
            raise ValueError('Invalid decision')
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            asset = db.execute('''SELECT a.protected, COALESCE(n.review,'pending') AS review
                FROM assets a LEFT JOIN notes n ON a.device=n.device AND a.volume=n.volume
                  AND a.media_id=n.media_id AND a.revision=n.revision
                WHERE a.device=? AND a.volume=? AND a.media_id=? AND a.revision=? AND a.available=1''',
                (device, volume, str(media_id), str(revision))).fetchone()
            if asset is None:
                raise ValueError('Asset changed or unavailable')
            if asset['protected'] and decision == 'unwanted':
                raise ValueError('Protected items cannot be marked unwanted')
            if record_history:
                db.execute('''INSERT INTO review_history
                    (batch_id, device, volume, media_id, revision, prev_review, prev_protected, new_decision)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (
                    batch_id or uuid.uuid4().hex, device, volume, str(media_id), str(revision),
                    asset['review'], int(asset['protected']), decision))
            if decision == 'protect':
                db.execute('UPDATE assets SET protected=1 WHERE device=? AND volume=? AND media_id=?',
                           (device, volume, str(media_id)))
            else:
                db.execute('''UPDATE notes SET review=? WHERE device=? AND volume=? AND media_id=? AND revision=?''',
                           (decision, device, volume, str(media_id), str(revision)))

    def mark_trashed(self, device, media_id, revision):
        """Mark an explicitly confirmed unwanted item unavailable after Android Trash."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            cur = db.execute('''UPDATE assets SET available=0
                WHERE device=? AND volume='selection' AND media_id=? AND revision=? AND protected=0
                  AND EXISTS (SELECT 1 FROM notes n WHERE n.device=assets.device AND n.volume=assets.volume
                              AND n.media_id=assets.media_id AND n.revision=assets.revision AND n.review='unwanted')''',
                (device, str(media_id), str(revision)))
            return bool(cur.rowcount)

    def marked_unwanted_items(self, folder=None, limit=300):
        """List available, unprotected items explicitly marked unwanted."""
        params = []
        where = "a.available=1 AND a.protected=0 AND COALESCE(n.review,'pending')='unwanted'"
        if folder:
            where += ' AND a.folder=?'
            params.append(folder)
        params.append(max(1, min(int(limit), 500)))
        with self.connect() as db:
            rows = db.execute(f'''SELECT a.device, a.volume, a.media_id, a.revision, a.folder, a.name,
                    a.captured, a.size, COALESCE(d.mime,'') AS mime,
                    (SELECT MIN(f.sample_time) FROM frames f WHERE f.device=a.device
                     AND f.volume=a.volume AND f.media_id=a.media_id AND f.revision=a.revision) AS preview_time
                FROM assets a
                LEFT JOIN notes n ON n.device=a.device AND n.volume=a.volume
                    AND n.media_id=a.media_id AND n.revision=a.revision
                LEFT JOIN asset_details d ON d.device=a.device AND d.volume=a.volume
                    AND d.media_id=a.media_id AND d.revision=a.revision
                WHERE {where}
                ORDER BY a.folder, a.size DESC, a.name LIMIT ?''', params).fetchall()
            return [dict(r) for r in rows]

    def unwanted_summary(self):
        with self.connect() as db:
            row = db.execute('''SELECT COUNT(*), COALESCE(SUM(a.size), 0)
                FROM assets a JOIN notes n ON n.device=a.device AND n.volume=a.volume
                    AND n.media_id=a.media_id AND n.revision=a.revision
                WHERE a.available=1 AND a.protected=0 AND n.review='unwanted' ''').fetchone()
            return {'count': int(row[0]), 'bytes': int(row[1])}

    def undo_count(self):
        with self.connect() as db:
            return int(db.execute('SELECT COUNT(DISTINCT batch_id) FROM review_history').fetchone()[0])

    def undo_last_review(self):
        """Revert the most recent review action (single item or batch) in LIFO order."""
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            last = db.execute(
                'SELECT batch_id, new_decision FROM review_history ORDER BY seq DESC LIMIT 1'
            ).fetchone()
            if last is None:
                return {'undone': 0, 'skipped': 0, 'remaining': 0, 'decision': None, 'names': []}
            batch_id = last['batch_id']
            decision = last['new_decision']
            rows = db.execute('''SELECT seq, device, volume, media_id, revision, prev_review, prev_protected
                FROM review_history WHERE batch_id=? ORDER BY seq DESC''', (batch_id,)).fetchall()
            undone = 0
            skipped = 0
            for row in rows:
                exists = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=?
                    AND media_id=? AND revision=? AND available=1''',
                    (row['device'], row['volume'], row['media_id'], row['revision'])).fetchone()
                if not exists:
                    skipped += 1
                    continue
                db.execute('UPDATE assets SET protected=? WHERE device=? AND volume=? AND media_id=?',
                           (int(row['prev_protected']), row['device'], row['volume'], row['media_id']))
                db.execute('''UPDATE notes SET review=? WHERE device=? AND volume=? AND media_id=? AND revision=?''',
                           (row['prev_review'], row['device'], row['volume'], row['media_id'], row['revision']))
                undone += 1
            db.execute('DELETE FROM review_history WHERE batch_id=?', (batch_id,))
            remaining = int(db.execute('SELECT COUNT(DISTINCT batch_id) FROM review_history').fetchone()[0])
            return {'undone': undone, 'skipped': skipped, 'remaining': remaining, 'decision': decision}

    def set_description(self, device, volume, media_id, revision, description):
        with self.connect() as db:
            cur = db.execute('''UPDATE notes SET description=? WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND EXISTS (SELECT 1 FROM assets a WHERE a.device=notes.device AND
                a.volume=notes.volume AND a.media_id=notes.media_id AND a.revision=notes.revision AND a.available=1)''',
                (description[:10000], device, volume, str(media_id), str(revision)))
            if not cur.rowcount:
                raise ValueError('Asset changed or unavailable')

    def frame_descriptions(self, device, volume, media_id, revision):
        with self.connect() as db:
            rows = db.execute('''SELECT sample_time,description,model FROM frame_descriptions
                WHERE device=? AND volume=? AND media_id=? AND revision=? ORDER BY sample_time''',
                (device, volume, media_id, revision))
            return [dict(row) for row in rows]

    def description_progress(self, model):
        with self.connect() as db:
            row = db.execute('''SELECT COUNT(*) AS total, COALESCE(SUM(EXISTS(
                SELECT 1 FROM frame_descriptions d WHERE d.device=a.device AND d.volume=a.volume
                AND d.media_id=a.media_id AND d.revision=a.revision AND d.model=?)),0) AS described
                FROM assets a WHERE a.available=1''', (model,)).fetchone()
            return dict(row)

    def undescribed_previews(self, model, limit=50, offset=0):
        with self.connect() as db:
            return [dict(row) for row in db.execute('''SELECT a.device,a.volume,a.media_id,a.revision,
                f.sample_time,f.path FROM assets a JOIN frames f ON f.device=a.device AND f.volume=a.volume
                AND f.media_id=a.media_id AND f.revision=a.revision
                WHERE a.available=1 AND f.sample_time=(SELECT MIN(f2.sample_time) FROM frames f2
                WHERE f2.device=a.device AND f2.volume=a.volume AND f2.media_id=a.media_id
                AND f2.revision=a.revision) AND NOT EXISTS (SELECT 1 FROM frame_descriptions d
                WHERE d.device=a.device AND d.volume=a.volume AND d.media_id=a.media_id
                AND d.revision=a.revision AND d.model=?)
                ORDER BY a.device,a.volume,a.media_id LIMIT ? OFFSET ?''',
                (model, min(max(limit, 1), 500), max(offset, 0)))]

    def save_frame_description(self, device, volume, media_id, revision, sample_time, description, model):
        with self.connect() as db:
            exists = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND available=1''', (device, volume, media_id, revision)).fetchone()
            if not exists:
                raise ValueError('Asset changed or unavailable')
            db.execute('''INSERT OR REPLACE INTO frame_descriptions
                (device,volume,media_id,revision,sample_time,description,model) VALUES(?,?,?,?,?,?,?)''',
                (device, volume, media_id, revision, sample_time, description[:4000], model))

    def set_tags(self, device, volume, media_id, revision, tags):
        normalized = ', '.join(dict.fromkeys(t.strip().lower()[:80] for t in tags.split(',') if t.strip()))
        with self.connect() as db:
            cur = db.execute('''UPDATE notes SET tags=? WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND EXISTS (SELECT 1 FROM assets a WHERE a.device=notes.device AND
                a.volume=notes.volume AND a.media_id=notes.media_id AND a.revision=notes.revision AND a.available=1)''',
                (normalized[:2000], device, volume, media_id, revision))
            if not cur.rowcount:
                raise ValueError('Asset changed or unavailable')

    def save_feedback(self, device, volume, media_id, revision, profile, decision):
        if profile not in ('personal', 'business') or decision not in ('candidate', 'skip'):
            raise ValueError('Invalid feedback')
        with self.connect() as db:
            row = db.execute('''SELECT n.tags FROM notes n JOIN assets a ON a.device=n.device
                AND a.volume=n.volume AND a.media_id=n.media_id AND a.revision=n.revision
                WHERE n.device=? AND n.volume=? AND n.media_id=? AND n.revision=? AND a.available=1''',
                (device, volume, media_id, revision)).fetchone()
            if row is None:
                raise ValueError('Asset changed or unavailable')
            db.execute('INSERT OR REPLACE INTO candidate_feedback VALUES(?,?,?,?,?,?,?)',
                       (device, volume, media_id, revision, profile, decision, row['tags']))

    def tag_preferences(self, profile):
        if profile not in ('personal', 'business'):
            raise ValueError('Invalid profile')
        with self.connect() as db:
            rows = db.execute('''SELECT f.tags,f.decision FROM candidate_feedback f JOIN assets a
                ON a.device=f.device AND a.volume=f.volume AND a.media_id=f.media_id
                AND a.revision=f.revision WHERE f.profile=? AND a.available=1''', (profile,)).fetchall()
        counts = {}
        for row in rows:
            for tag in set(t.strip() for t in row['tags'].split(',') if t.strip()):
                positive, total = counts.get(tag, (0, 0))
                counts[tag] = (positive + (1 if row['decision'] == 'candidate' else -1), total + 1)
        return {tag: round(10 * positive / total) for tag, (positive, total) in counts.items() if total >= 2}

    def revoke_device(self, device):
        with self.connect() as db:
            db.execute('UPDATE assets SET available=0 WHERE device=?', (device,))
            db.execute('DELETE FROM device_scope WHERE device=?', (device,))

    def reconcile_camera_scope(self, device, visible_ids, complete):
        if len(visible_ids) > 20000 or any(
                not isinstance(value, str) or len(value) != 64 or
                any(c not in '0123456789abcdef' for c in value) for value in visible_ids):
            raise ValueError('Invalid Camera scope')
        with self.connect() as db:
            db.execute('CREATE TEMP TABLE visible_media (id TEXT PRIMARY KEY)')
            db.executemany('INSERT OR IGNORE INTO visible_media VALUES(?)', [(value,) for value in visible_ids])
            # Formerly hidden items need fresh previews before becoming available again.
            refresh = [row['media_id'] for row in db.execute('''SELECT a.media_id FROM assets a
                JOIN visible_media v ON a.media_id=v.id
                WHERE a.device=? AND a.folder='Camera' AND a.available=0''', (device,))]
            if complete:
                db.execute('''UPDATE assets SET available=0 WHERE device=? AND folder='Camera'
                    AND available=1 AND NOT EXISTS
                    (SELECT 1 FROM visible_media v WHERE v.id=assets.media_id)''', (device,))
            db.execute('''INSERT INTO device_scope(device,complete) VALUES(?,?)
                ON CONFLICT(device) DO UPDATE SET complete=excluded.complete,reconciled_at=CURRENT_TIMESTAMP''',
                (device, int(complete)))
            return refresh

    def scope_status(self):
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT device,complete,reconciled_at FROM device_scope ORDER BY reconciled_at DESC')]

    def search(self, query='', profile='personal', limit=100, usage=None, offset=0, folder=None):
        if profile not in ('personal', 'business'):
            raise PermissionError('Phone media unavailable for this profile')
        if usage is not None and usage not in ('unused', 'editing', 'used', 'published'):
            raise ValueError('Invalid usage status')
        if not isinstance(offset, int) or offset < 0 or offset > 10000000:
            raise ValueError('Invalid page offset')
        if folder is not None and folder not in ('Camera', 'Screenshots', 'Downloads', 'Messaging', 'Other', 'Selected'):
            raise ValueError('Invalid folder')
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                '''SELECT a.*,n.tags,n.description,n.review,d.mime,d.duration,d.sampling_limited,l.studio_media_id,p.photo_path,c.captured_at_ms,
                   COALESCE(u.status,'unused') AS usage_status,e.name AS event_name
                   FROM assets a LEFT JOIN notes n
                   ON a.device=n.device AND a.volume=n.volume AND a.media_id=n.media_id
                   LEFT JOIN asset_details d ON a.device=d.device AND a.volume=d.volume
                     AND a.media_id=d.media_id AND a.revision=d.revision
                   LEFT JOIN studio_links l ON a.device=l.device AND a.volume=l.volume
                     AND a.media_id=l.media_id AND a.revision=l.revision
                   LEFT JOIN photo_links p ON a.device=p.device AND a.volume=p.volume
                     AND a.media_id=p.media_id AND a.revision=p.revision
                   LEFT JOIN capture_times c ON a.device=c.device AND a.volume=c.volume
                     AND a.media_id=c.media_id AND a.revision=c.revision
                   LEFT JOIN speech_transcripts t ON a.device=t.device AND a.volume=t.volume
                     AND a.media_id=t.media_id AND a.revision=t.revision
                   LEFT JOIN asset_usage u ON a.device=u.device AND a.volume=u.volume
                     AND a.media_id=u.media_id AND a.revision=u.revision AND u.profile=?
                   LEFT JOIN event_members em ON a.device=em.device AND a.volume=em.volume
                     AND a.media_id=em.media_id AND a.revision=em.revision
                   LEFT JOIN user_events e ON e.id=em.event_id
                   WHERE a.available=1 AND (a.name LIKE ? OR a.folder LIKE ?
                   OR n.tags LIKE ? OR n.description LIKE ? OR t.search_text LIKE ? OR e.name LIKE ?
                   OR EXISTS (SELECT 1 FROM frame_descriptions fd WHERE fd.device=a.device
                       AND fd.volume=a.volume AND fd.media_id=a.media_id AND fd.revision=a.revision
                       AND fd.description LIKE ?))
                   AND (? IS NULL OR COALESCE(u.status,'unused')=?)
                   AND (? IS NULL OR a.folder=?)
                   ORDER BY a.captured DESC,a.device,a.volume,a.media_id LIMIT ? OFFSET ?''',
                (profile,) + ('%' + query + '%',) * 7 + (usage, usage, folder, folder, min(max(limit, 1), 500), offset))]

    def set_event(self, device, volume, media_id, revision, name):
        name = name.strip()
        if len(name) > 200:
            raise ValueError('Event name is too long')
        with self.connect() as db:
            asset = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND available=1''', (device, volume, media_id, revision)).fetchone()
            if not asset:
                raise ValueError('Asset changed or unavailable')
            if not name:
                db.execute('DELETE FROM event_members WHERE device=? AND volume=? AND media_id=? AND revision=?',
                           (device, volume, media_id, revision))
                return
            event_id = hashlib.sha256(name.casefold().encode('utf-8')).hexdigest()
            db.execute('INSERT OR IGNORE INTO user_events VALUES(?,?)', (event_id, name))
            db.execute('INSERT OR REPLACE INTO event_members VALUES(?,?,?,?,?)',
                       (device, volume, media_id, revision, event_id))

    def set_usage(self, device, volume, media_id, revision, profile, status):
        if profile not in ('personal', 'business') or status not in ('unused', 'editing', 'used', 'published'):
            raise ValueError('Invalid usage')
        with self.connect() as db:
            row = db.execute('''SELECT 1 FROM assets WHERE device=? AND volume=? AND media_id=?
                AND revision=? AND available=1''', (device, volume, media_id, revision)).fetchone()
            if not row:
                raise ValueError('Asset changed or unavailable')
            db.execute('INSERT OR REPLACE INTO asset_usage VALUES(?,?,?,?,?,?)',
                       (device, volume, media_id, revision, profile, status))

    def save_transcript(self, device, volume, media_id, revision, segments):
        if not isinstance(segments, list) or len(segments) > 10000:
            raise ValueError('Invalid transcript')
        text = ' '.join(str(segment.get('text', '')) for segment in segments)[:500000]
        self.asset_revision(device, volume, media_id, revision)
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO speech_transcripts VALUES(?,?,?,?,?,?)',
                       (device, volume, media_id, revision, json.dumps(segments, ensure_ascii=False), text))

    def transcript(self, device, volume, media_id, revision):
        with self.connect() as db:
            row = db.execute('''SELECT segments FROM speech_transcripts WHERE device=? AND volume=?
                AND media_id=? AND revision=?''', (device, volume, media_id, revision)).fetchone()
            return json.loads(row['segments']) if row else []

    def save_scenes(self, device, volume, media_id, revision, scenes):
        if not isinstance(scenes, list) or len(scenes) > 10000:
            raise ValueError('Invalid scenes')
        import math
        for scene in scenes:
            start, end = float(scene['start']), float(scene['end'])
            if not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                raise ValueError('Invalid scene range')
        self.asset_revision(device, volume, media_id, revision)
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO video_scenes VALUES(?,?,?,?,?)',
                       (device, volume, media_id, revision, json.dumps(scenes)))

    def scenes(self, device, volume, media_id, revision):
        with self.connect() as db:
            row = db.execute('''SELECT scenes FROM video_scenes WHERE device=? AND volume=?
                AND media_id=? AND revision=?''', (device, volume, media_id, revision)).fetchone()
            return json.loads(row['scenes']) if row else []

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
        if not isinstance(months, int) or isinstance(months, bool) or not 4 <= months <= 120:
            raise ValueError('Choose an archive age between 4 and 120 months')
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
                elif item['review'] == 'unwanted':
                    reason = 'held for unwanted-media review'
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
