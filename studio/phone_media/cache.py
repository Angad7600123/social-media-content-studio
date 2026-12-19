"""Clear expired, owned preview files only."""
import re
import time
from pathlib import Path


def clear_expired(root, hours=24, now=None):
    root = Path(root)
    if root.is_symlink():
        raise ValueError('Preview cache cannot be a symlink')
    if not root.exists():
        return 0
    base = root.resolve(strict=True)
    count = 0
    for path in base.iterdir():
        if path.is_symlink() or not path.is_file() or not re.fullmatch(r'[a-f0-9]{64}\.jpg', path.name):
            continue
        if (now or time.time()) - path.stat().st_mtime >= hours * 3600:
            path.unlink()
            count += 1
    return count
