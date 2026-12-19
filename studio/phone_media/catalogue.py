"""Local metadata catalogue and conservative storage recommendations."""
import calendar
import sqlite3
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
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def ingest(self, device, volume, items, allowed_folders):
        """Accept only permitted metadata. Never reads or writes phone files."""
        count = 0
        with self.connect() as db:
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
                count += 1
        return count

    def set_protected(self, device, volume, media_id, protected):
        with self.connect() as db:
            cur = db.execute('UPDATE assets SET protected=? WHERE device=? AND volume=? AND media_id=?',
                             (int(protected), device, volume, str(media_id)))
            if not cur.rowcount:
                raise KeyError(media_id)

    def revoke_device(self, device):
        with self.connect() as db:
            db.execute('UPDATE assets SET available=0 WHERE device=?', (device,))

    def search(self, query='', profile='personal', limit=100):
        if profile not in ('personal', 'business'):
            raise PermissionError('Phone media unavailable for this profile')
        with self.connect() as db:
            return [dict(row) for row in db.execute(
                'SELECT * FROM assets WHERE available=1 AND (name LIKE ? OR folder LIKE ?) LIMIT ?',
                ('%' + query + '%', '%' + query + '%', min(max(limit, 1), 500)))]

    def archive_report(self, today=None, months=5):
        if months not in (4, 5):
            raise ValueError('Choose four or five months')
        today = today or date.today()
        month_index = today.year * 12 + today.month - 1 - months
        year, month0 = divmod(month_index, 12)
        cutoff = date(year, month0 + 1, min(today.day, calendar.monthrange(year, month0 + 1)[1]))
        output = []
        with self.connect() as db:
            for row in db.execute('SELECT * FROM assets'):
                item = dict(row)
                try:
                    captured = date.fromisoformat(item['captured'])
                except (TypeError, ValueError):
                    captured = None
                if not item['available']:
                    reason = 'unavailable'
                elif item['protected']:
                    reason = 'protected'
                elif captured is None or captured > today:
                    reason = 'uncertain date'
                elif captured >= cutoff:
                    reason = 'not older than cutoff'
                elif item['folder'].casefold() == 'camera':
                    reason = 'verify existing Camera backup'
                else:
                    reason = 'other folder backup unverified'
                output.append({'media_id': item['media_id'], 'size': item['size'], 'reason': reason})
        return {'cutoff': cutoff.isoformat(), 'items': output}
