"""Opt-in, read-only phone catalogue view in the local Studio."""
import html
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from .catalogue import Catalogue


def make_router(content_root):
    router = APIRouter()
    root = content_root / 'Phone Media'

    @router.get('/phone-media', response_class=HTMLResponse)
    def index(q: str = ''):
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        items = catalogue.search(q)
        cards = []
        for item in items:
            name = html.escape(item['name'])
            folder = html.escape(item['folder'])
            description = html.escape(item['description'] or '')
            frames = catalogue.frames(item['device'], item['volume'], item['media_id'])
            preview = ''
            if frames:
                query = urlencode({'device': item['device'], 'volume': item['volume'],
                                   'media_id': item['media_id'], 'sample_time': frames[0]['sample_time']})
                preview = f"<br><img src='/phone-media/frame?{html.escape(query, quote=True)}' width='180' alt='Selected preview'>"
            cards.append(f'<li><strong>{name}</strong> · {folder}{preview}<br>{description}</li>')
        report = catalogue.archive_report()
        held = sum(i['size'] for i in report['items'] if i['reason'] in
                   ('protected', 'review pending', 'uncertain date', 'unavailable',
                    'held for project, offline access or unsupported media'))
        return ("<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Phone Media</title><style>body{font:16px system-ui;max-width:900px;margin:2rem auto;"
                "padding:0 1rem;color:#182339}li{padding:.7rem;border-bottom:1px solid #ddd}</style>"
                "<h1>Phone Media</h1><p>Read-only catalogue of selected previews. "
                "Availability does not confirm the phone is connected.</p>"
                f"<form><input name='q' value='{html.escape(q, quote=True)}' placeholder='Search'>"
                "<button>Search</button></form><ul>" +
                (''.join(cards) or '<li>No matching media.</li>') +
                f"</ul><h2>Storage review</h2><p>Cutoff {report['cutoff']}. "
                f"{held} bytes held for review. No files are removed.</p>"
                "<p><a href='/'>Back to Studio</a></p>")

    @router.get('/phone-media/frame')
    def frame(device: str, volume: str, media_id: str, sample_time: float):
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        matches = [f for f in catalogue.frames(device, volume, media_id)
                   if f['sample_time'] == sample_time]
        if not matches:
            raise HTTPException(404, 'Preview unavailable')
        cache = (root / '.Temporary' / 'Previews').resolve()
        path = __import__('pathlib').Path(matches[0]['path']).resolve()
        if not path.is_relative_to(cache) or not path.is_file():
            raise HTTPException(404, 'Preview unavailable')
        return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})
    return router
