"""Local, revision-scoped AI content types for human review."""
import sqlite3
from contextlib import closing
from pathlib import Path

MODEL = 'qwen3-vl:4b-instruct:content-type-v1'
LABELS = ('document', 'screen', 'scene', 'other', 'uncertain')


class Classifications:
    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.path = Path(catalogue.path).parent / 'local-categories.sqlite'
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('''CREATE TABLE IF NOT EXISTS classifications (
                device TEXT NOT NULL, volume TEXT NOT NULL, media_id TEXT NOT NULL,
                revision TEXT NOT NULL, model TEXT NOT NULL, category TEXT NOT NULL,
                sample_time REAL NOT NULL, PRIMARY KEY(device,volume,media_id,revision,model))''')

    def _attach(self, db):
        db.execute('ATTACH DATABASE ? AS categories', (str(self.path),))

    def candidates(self, limit=100, offset=0):
        with self.catalogue.connect() as db:
            self._attach(db)
            rows = db.execute('''SELECT a.device,a.volume,a.media_id,a.revision,f.sample_time,f.path
                FROM assets a JOIN frames f ON f.device=a.device AND f.volume=a.volume
                  AND f.media_id=a.media_id AND f.revision=a.revision
                WHERE a.available=1 AND f.sample_time=(SELECT MIN(f2.sample_time) FROM frames f2
                  WHERE f2.device=a.device AND f2.volume=a.volume AND f2.media_id=a.media_id
                  AND f2.revision=a.revision)
                  AND NOT EXISTS (SELECT 1 FROM categories.classifications c WHERE c.device=a.device
                    AND c.volume=a.volume AND c.media_id=a.media_id AND c.revision=a.revision AND c.model=?)
                ORDER BY a.device,a.volume,a.media_id LIMIT ? OFFSET ?''',
                (MODEL, min(max(limit, 1), 500), max(0, offset)))
            return [dict(row) for row in rows]

    def save(self, frame, category):
        if category not in LABELS:
            raise ValueError('Invalid category')
        with self.catalogue.connect() as db:
            self._attach(db)
            row = db.execute('''SELECT 1 FROM assets a JOIN frames f ON a.device=f.device
                AND a.volume=f.volume AND a.media_id=f.media_id AND a.revision=f.revision
                WHERE a.device=? AND a.volume=? AND a.media_id=? AND a.revision=? AND a.available=1
                AND f.sample_time=? AND f.path=?''',
                (frame['device'], frame['volume'], frame['media_id'], frame['revision'],
                 frame['sample_time'], frame['path'])).fetchone()
            if not row:
                raise ValueError('Asset or preview changed')
            db.execute('INSERT OR REPLACE INTO categories.classifications VALUES(?,?,?,?,?,?,?)',
                (frame['device'], frame['volume'], frame['media_id'], frame['revision'], MODEL,
                 category, frame['sample_time']))

    def groups(self):
        with self.catalogue.connect() as db:
            self._attach(db)
            rows = db.execute('''SELECT c.category,COUNT(*) AS count FROM categories.classifications c
                JOIN assets a ON a.device=c.device AND a.volume=c.volume AND a.media_id=c.media_id
                AND a.revision=c.revision AND a.available=1 WHERE c.model=? GROUP BY c.category''', (MODEL,))
            return {row['category']: row['count'] for row in rows}

    def items(self, category, offset=0, limit=101):
        if category not in LABELS or not 0 <= offset <= 10000000:
            raise ValueError('Invalid review selection')
        with self.catalogue.connect() as db:
            self._attach(db)
            rows = db.execute('''SELECT a.name,a.folder,a.device,a.volume,a.media_id,a.revision,c.sample_time
                FROM categories.classifications c JOIN assets a ON a.device=c.device AND a.volume=c.volume
                AND a.media_id=c.media_id AND a.revision=c.revision AND a.available=1
                WHERE c.model=? AND c.category=? ORDER BY a.captured DESC,a.device,a.volume,a.media_id
                LIMIT ? OFFSET ?''', (MODEL, category, min(max(limit, 1), 500), offset))
            return [dict(row) for row in rows]
