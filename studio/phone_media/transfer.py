"""Stage one explicitly selected local file and verify its supplied digest."""
import hashlib
import os
import shutil
import tempfile
from pathlib import Path


def stage_original(source, expected_sha256, staging, extension=None):
    source = Path(source).resolve(strict=True)
    staging = Path(staging).resolve()
    expected = expected_sha256.lower()
    if len(expected) != 64 or any(c not in '0123456789abcdef' for c in expected):
        raise ValueError('Expected SHA-256 must have 64 hexadecimal characters')
    if not source.is_file():
        raise ValueError('Source must be a file')
    staging.mkdir(parents=True, exist_ok=True)
    suffix = extension if extension is not None else source.suffix.lower()
    if not __import__('re').fullmatch(r'\.[a-z0-9]{1,8}', suffix):
        raise ValueError('Invalid file extension')
    target = staging / (expected + suffix)
    if target.exists():
        if (target.is_symlink() or not target.is_file() or digest_file(target) != expected
                or digest_file(source) != expected):
            raise ValueError('Existing staged file does not match')
        return {'path': str(target), 'sha256': expected, 'existing': True}
    if shutil.disk_usage(staging).free < source.stat().st_size * 2:
        raise ValueError('Not enough free space for staging and import')
    fd, temporary = tempfile.mkstemp(prefix='transfer-', suffix='.partial', dir=staging)
    try:
        digest = hashlib.sha256()
        with os.fdopen(fd, 'wb') as dest, source.open('rb') as input_file:
            for chunk in iter(lambda: input_file.read(1024 * 1024), b''):
                digest.update(chunk)
                dest.write(chunk)
        if digest.hexdigest() != expected:
            raise ValueError('Source digest does not match')
        # Windows rename refuses to overwrite an existing destination.
        try:
            if os.name != 'nt':
                raise RuntimeError('Staging currently requires Windows')
            os.rename(temporary, target)
        except FileExistsError:
            if target.is_symlink() or digest_file(target) != expected:
                raise ValueError('Existing staged file does not match')
        return {'path': str(target), 'sha256': expected, 'existing': False}
    finally:
        Path(temporary).unlink(missing_ok=True)


def digest_file(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()
