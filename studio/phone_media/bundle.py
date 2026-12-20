"""Import explicit preview bundles without extracting archive paths."""
import hashlib
import json
import math
import os
import zipfile
from pathlib import Path
from .cache import clear_expired

ALLOWED_FOLDERS = {'Selected', 'Camera', 'Other', 'Screenshots', 'Downloads', 'Messaging'}


def import_bundle(catalogue, bundle_path, cache_path):
    cache = Path(cache_path).resolve()
    with zipfile.ZipFile(bundle_path) as bundle:
        names = bundle.namelist()
        if len(names) != len(set(names)) or len(names) > 5001:
            raise ValueError('Invalid bundle entries')
        manifest_info = bundle.getinfo('manifest.json')
        if manifest_info.file_size > 2_000_000:
            raise ValueError('Manifest too large')
        manifest = json.loads(bundle.read(manifest_info))
        items = manifest['items']
        pending = []
        total = 0
        for item in items:
            if item.get('folder') not in ALLOWED_FOLDERS:
                raise ValueError('Unexpected folder')
            for frame in item.get('frames', []):
                path = frame['path']
                time = float(frame['time'])
                if not path.startswith('previews/') or not path.endswith('.jpg') or not math.isfinite(time) or time < 0:
                    raise ValueError('Invalid frame')
                info = bundle.getinfo(path)
                total += info.file_size
                if info.file_size > 5_000_000 or total > 100_000_000:
                    raise ValueError('Preview limit exceeded')
                data = bundle.read(info)
                if not data.startswith(b'\xff\xd8\xff'):
                    raise ValueError('Invalid JPEG')
                pending.append((item, time, data))
        cache.mkdir(parents=True, exist_ok=True)
        clear_expired(cache)
        current = sum(p.stat().st_size for p in cache.iterdir() if p.is_file() and not p.is_symlink())
        if current + total > 2 * 1024**3:
            raise ValueError('Preview cache limit reached')
        accepted = catalogue.ingest(manifest['device'], manifest['volume'], items,
                                    ALLOWED_FOLDERS, manifest['scan_id'])
        for item, time, data in pending:
            destination = cache / (hashlib.sha256(data).hexdigest() + '.jpg')
            try:
                fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                if destination.is_symlink() or not destination.is_file() or hashlib.sha256(destination.read_bytes()).digest() != hashlib.sha256(data).digest():
                    raise ValueError('Cached preview mismatch')
            else:
                with os.fdopen(fd, 'wb') as output:
                    output.write(data)
            catalogue.add_frame(manifest['device'], manifest['volume'], item['id'],
                                item['revision'], time, destination)
    return {'accepted': accepted, 'frames': len(pending)}
