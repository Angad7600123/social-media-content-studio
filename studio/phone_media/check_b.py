"""Check B with a disposable byte sequence."""
import hashlib
import tempfile
from pathlib import Path
from .transfer import stage_original


def run():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        source = root / 'fixture.mp4'
        source.write_bytes(b'synthetic selected bytes')
        expected = hashlib.sha256(source.read_bytes()).hexdigest()
        try:
            stage_original(source, '0' * 64, root / 'staging')
        except ValueError:
            pass
        else:
            raise AssertionError('Incorrect digest accepted')
        first = stage_original(source, expected, root / 'staging')
        repeat = stage_original(source, expected, root / 'staging')
        assert repeat['existing'] and first['path'] == repeat['path']
        assert source.read_bytes() == b'synthetic selected bytes'
    print('Check B passed')


if __name__ == '__main__':
    run()
