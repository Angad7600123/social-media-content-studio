"""Resume the saved USB review using previews received by the paired companion."""

import http.client
import json
import sqlite3
import time
from contextlib import closing
from itertools import groupby
from pathlib import Path

from . import usb_review as review
from .catalogue import Catalogue
from .classifications import Classifications
from .paired_receiver import PairedStore


def ready_item(db, device, cache, paired_device=None):
    frames = db.execute("""SELECT i.media_id,i.revision,i.mime,f.sample_time,f.path
        FROM items i JOIN media.assets a ON a.device=? AND a.media_id=i.media_id
            AND a.revision=i.revision AND a.size=i.size AND a.volume='selection' AND a.available=1
        JOIN media.frames f ON f.device=a.device AND f.volume=a.volume
            AND f.media_id=a.media_id AND f.revision=a.revision
        WHERE i.device=? AND i.state='pending' AND i.android_id>=0
        ORDER BY i.added DESC,i.media_id,f.sample_time""", (paired_device or device, device))
    for _, group in groupby(frames, key=lambda row: row['media_id']):
        item = None
        samples = []
        for row in group:
            item = row
            path = Path(row['path'])
            try:
                if not path.is_symlink() and path.is_file() and path.resolve().is_relative_to(cache):
                    samples.append((row['sample_time'], path))
            except OSError:
                continue
        if samples:
            if item['mime'].startswith('image/'):
                samples = samples[:1]
            elif len(samples) > 3:
                samples = [samples[0], samples[len(samples) // 2], samples[-1]]
            return item, samples
    return None


def matching_inventory(db, saved_device, paired_device):
    rows = db.execute("""SELECT 1 FROM items i JOIN media.assets a
        ON a.media_id=i.media_id AND a.revision=i.revision AND a.size=i.size
        WHERE i.device=? AND i.android_id>=0 AND a.device=?
            AND a.volume='selection' AND a.available=1 LIMIT 3""", (saved_device, paired_device))
    return len(rows.fetchall()) == 3


def run(reinstalled_device=None):
    catalogue = Catalogue(review.ROOT / 'Metadata' / 'catalogue.sqlite')
    categories = Classifications(catalogue)
    paired = PairedStore(review.ROOT)
    cache = review.CACHE.resolve()
    with closing(review.connect()) as db:
        saved = {row[0] for row in db.execute('SELECT DISTINCT device FROM items')}
        authorised = {row['device'] for row in paired.devices()}
        devices = sorted(saved & authorised)
        if reinstalled_device:
            devices = sorted(saved) if len(saved) == 1 and reinstalled_device in authorised else []
        indexed = db.execute('SELECT COUNT(*) FROM items').fetchone()[0]
        previous = db.execute('SELECT skipped FROM run_status WHERE id=1').fetchone()
        skipped = previous[0] if previous else 0
        if len(devices) != 1:
            review.status(db, 'paused', indexed, skipped, 'The saved review must match one paired phone')
            return
        device = devices[0]
        paired_device = reinstalled_device or device
        db.execute('ATTACH DATABASE ? AS media', (str(catalogue.path),))
        delay = 10
        while not review.STOP.exists():
            if not any(row['device'] == paired_device for row in paired.devices()):
                review.status(db, 'paused', indexed, skipped, 'The review phone was unpaired')
                return
            if paired_device != device and not matching_inventory(db, device, paired_device):
                review.status(db, 'waiting', indexed, skipped, 'Waiting to match the reinstalled companion to the saved review')
                for _ in range(10):
                    if review.STOP.exists():
                        break
                    time.sleep(1)
                continue
            candidate = ready_item(db, device, cache, paired_device)
            if not candidate:
                pending = db.execute("""SELECT COUNT(*) FROM items
                    WHERE device=? AND android_id>=0 AND state='pending'""", (device,)).fetchone()[0]
                if pending == 0:
                    remaining = db.execute("SELECT COUNT(*) FROM items WHERE state='pending'").fetchone()[0]
                    if remaining:
                        review.status(db, 'paused', indexed, skipped, 'Paired review complete for matching items. USB-only items remain.')
                    else:
                        review.status(db, 'complete', indexed, skipped, 'Paired review complete')
                    return
                review.status(db, 'waiting', indexed, skipped, 'Waiting for matching previews from the paired phone over Tailscale')
                wait = 10
            else:
                item, samples = candidate
                media_id, revision = item['media_id'], item['revision']
                review.status(db, 'analysing', indexed, skipped, 'Reviewing paired phone previews over Tailscale')
                try:
                    results = [review.classify(path) for _, path in samples]
                    measurements = [review.analyse_preview(path) for _, path in samples]
                    category = max(review.LABELS, key=lambda label: sum(r['category'] == label for r in results))
                    issues = sorted({issue for result in results for issue in result['issues']})
                    sample_time, path = samples[0]
                    categories.save({'device': paired_device, 'volume': 'selection', 'media_id': media_id,
                                     'revision': revision, 'sample_time': sample_time, 'path': str(path)}, category)
                    db.execute("""UPDATE items SET state='analysed',category=?,issues=?,measured=?,samples=?,error=NULL
                        WHERE device=? AND media_id=? AND revision=? AND state='pending'""",
                        (category, json.dumps(issues), json.dumps(measurements),
                         json.dumps([sample_time for sample_time, _ in samples]), device, media_id, revision))
                    review.status(db, 'analysing', indexed, skipped, 'Reviewing paired phone previews over Tailscale')
                    delay = 10
                    continue
                except RuntimeError as error:
                    if str(error) == 'Local model returned invalid structured output':
                        db.execute("""UPDATE items SET state='unavailable',error='AI could not assess the sampled preview'
                            WHERE device=? AND media_id=? AND revision=? AND state='pending'""",
                            (device, media_id, revision))
                        review.status(db, 'analysing', indexed, skipped, 'Reviewing paired phone previews over Tailscale')
                        continue
                    review.status(db, 'waiting', indexed, skipped, 'Local AI unavailable. Retrying paired preview review.')
                except (OSError, ValueError, MemoryError, http.client.HTTPException, sqlite3.OperationalError):
                    review.status(db, 'waiting', indexed, skipped, 'Paired preview changed or could not be read. Retrying.')
                wait = delay
                delay = min(delay * 2, 120)
            for _ in range(wait):
                if review.STOP.exists():
                    break
                time.sleep(1)
        review.status(db, 'paused', indexed, skipped, 'Paired preview review stopped')
