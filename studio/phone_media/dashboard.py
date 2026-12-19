"""Opt-in, read-only phone catalogue view in the local Studio."""
import html
import secrets
from pathlib import Path
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from .catalogue import Catalogue


def make_router(content_root):
    router = APIRouter()
    root = content_root / 'Phone Media'
    csrf = secrets.token_urlsafe(32)

    class Review(BaseModel):
        device: str = Field(max_length=200)
        volume: str = Field(max_length=200)
        media_id: str = Field(max_length=200)
        revision: str = Field(max_length=200)
        decision: str = Field(max_length=20)

    class ImportBundle(BaseModel):
        path: str = Field(min_length=1, max_length=2048)

    class Analyse(BaseModel):
        device: str = Field(max_length=200)
        volume: str = Field(max_length=200)
        media_id: str = Field(max_length=200)
        revision: str = Field(max_length=200)

    class Evidence(Analyse):
        account: str = Field(min_length=1, max_length=200)
        verified_on: str = Field(min_length=10, max_length=10)
        quality: str = Field(min_length=1, max_length=100)
        viewed: bool

    class Tags(Analyse):
        tags: str = Field(max_length=2000)

    class Feedback(Analyse):
        profile: str = Field(max_length=20)
        decision: str = Field(max_length=20)

    @router.get('/phone-media', response_class=HTMLResponse)
    def index(q: str = '', months: int = 5):
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        items = catalogue.search(q)
        cards = []
        for item in items:
            name = html.escape(item['name'])
            folder = html.escape(item['folder'])
            description = html.escape(item['description'] or '')
            frames = catalogue.frames(item['device'], item['volume'], item['media_id'])
            descriptions = catalogue.frame_descriptions(item['device'], item['volume'],
                                                         item['media_id'], item['revision'])
            preview = ''
            if frames:
                query = urlencode({'device': item['device'], 'volume': item['volume'],
                                   'media_id': item['media_id'], 'sample_time': frames[0]['sample_time']})
                preview = f"<br><img loading='lazy' src='/phone-media/frame?{html.escape(query, quote=True)}' width='180' alt='Selected preview'>"
                if len(frames) > 1:
                    all_frames = []
                    for frame in frames:
                        frame_query = urlencode({'device': item['device'], 'volume': item['volume'],
                                                 'media_id': item['media_id'], 'sample_time': frame['sample_time']})
                        all_frames.append(f"<figure><img loading='lazy' width='160' src='/phone-media/frame?"
                                          f"{html.escape(frame_query, quote=True)}' alt='Sampled frame'>"
                                          f"<figcaption>Requested at {frame['sample_time']:.1f}s</figcaption></figure>")
                    preview += '<details><summary>Sampled frames</summary><p>Samples may miss moments between frames.</p>' + ''.join(all_frames) + '</details>'
            attributes = ' '.join(f'data-{key}="{html.escape(str(item[key]), quote=True)}"'
                                  for key in ('device', 'volume', 'media_id', 'revision'))
            buttons = ''.join(f'<button type="button" data-decision="{decision}">{label}</button> '
                              for decision, label in [('keep', 'Keep'), ('protect', 'Protect'),
                                                      ('unwanted', 'Mark unwanted'), ('later', 'Review later')])
            if frames:
                buttons += '<button type="button" data-analyse="1">Describe sampled frames locally</button> '
            buttons += '<button type="button" data-evidence="1">Record backup check</button> '
            buttons += ('<button type="button" data-tags="1">Edit tags</button> '
                        '<button type="button" data-feedback="personal">Personal candidate</button> '
                        '<button type="button" data-feedback="business">Business candidate</button> '
                        '<button type="button" data-skip="personal">Skip for personal</button> '
                        '<button type="button" data-skip="business">Skip for business</button> ')
            observed = ''.join(f"<li>{entry['sample_time']:.1f}s · {html.escape(entry['description'])}</li>"
                               for entry in descriptions)
            cards.append(f'<li {attributes}><strong>{name}</strong> · {folder}{preview}<br>{description}'
                         f'<br>Tags {html.escape(item["tags"] or "none")}<br>Status {html.escape(item["review"] or "pending")} '
                         f'{"· protected" if item["protected"] else ""}<br>{buttons}<span class="message"></span>'
                         + (f'<details><summary>Local frame descriptions</summary><ul>{observed}</ul></details>' if observed else '') +
                         f'<details><summary>Original transfer identity</summary>'
                         f'<p>Device <code>{html.escape(str(item["device"]))}</code><br>'
                         f'Volume <code>{html.escape(str(item["volume"]))}</code><br>'
                         f'Media ID <code>{html.escape(str(item["media_id"]))}</code><br>'
                         f'Revision <code>{html.escape(str(item["revision"]))}</code></p></details></li>')
        if months not in (4, 5):
            raise HTTPException(400, 'Choose four or five months')
        report = catalogue.archive_report(months=months)
        held = sum(i['size'] for i in report['items'] if i['reason'] in
                   ('protected', 'review pending', 'uncertain date', 'unavailable',
                    'held for project, offline access or unsupported media'))
        counts = {}
        for item in report['items']:
            counts[item['reason']] = counts.get(item['reason'], 0) + 1
        breakdown = ''.join(f'<li>{html.escape(reason)} · {count} items</li>'
                            for reason, count in sorted(counts.items()))
        return ("<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Phone Media</title><style>body{font:16px system-ui;max-width:900px;margin:2rem auto;"
                "padding:0 1rem;color:#182339}li{padding:.7rem;border-bottom:1px solid #ddd}button{margin:.3rem}</style>"
                "<h1>Phone Media</h1><p>Selected previews. Availability does not confirm the phone is connected. "
                "Marking an item unwanted records your choice and does not remove it.</p>"
                "<p><a href='/phone-media/candidates'>Technical suggestions</a></p>"
                "<p>Import a preview bundle saved in the content folder.</p>"
                "<input id='bundle-path' placeholder='Full path to preview ZIP' size='45'>"
                "<button id='import-bundle' type='button'>Import previews</button><span id='import-message'></span>"
                f"<form><input name='q' value='{html.escape(q, quote=True)}' placeholder='Search'>"
                "<button>Search</button></form><ul>" +
                (''.join(cards) or '<li>No matching media.</li>') +
                f"</ul><h2>Storage review</h2><p>Cutoff {report['cutoff']}. "
                f"{held} bytes held for review. No files are removed.</p><ul>{breakdown}</ul>"
                "<p><a href='/phone-media?months=4'>Four-month cutoff</a> · "
                "<a href='/phone-media?months=5'>Five-month cutoff</a> · <a href='/'>Back to Studio</a></p>"
                f"<script>const token='{csrf}';"
                """document.querySelectorAll('button[data-decision]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset;
                    const response=await fetch('/phone-media/review', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,
                          revision:d.revision,decision:b.dataset.decision})});
                    row.querySelector('.message').textContent=response.ok ? ' Saved' : ' Could not save. Reload and try again.';
                }));
                document.getElementById('import-bundle').addEventListener('click', async () => {
                    const message=document.getElementById('import-message');
                    message.textContent=' Importing…';
                    const response=await fetch('/phone-media/import', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({path:document.getElementById('bundle-path').value})});
                    message.textContent=response.ok ? ' Imported. Reload to view.' : ' Import failed. Check the bundle path.';
                });
                document.querySelectorAll('button[data-analyse]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, message=row.querySelector('.message');
                    message.textContent=' Analysing locally…';
                    const response=await fetch('/phone-media/describe', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision})});
                    message.textContent=response.ok ? ' Description saved. Reload to view.' : ' Local analysis unavailable.';
                }));
                document.querySelectorAll('button[data-evidence]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, message=row.querySelector('.message');
                    const account=prompt('Which Google account did you check?');
                    if (!account) return;
                    const verified_on=prompt('Date checked, YYYY-MM-DD');
                    if (!verified_on) return;
                    const quality=prompt('Backup quality shown for this item');
                    if (!quality || !confirm('Did you view or play this item in the correct cloud account?')) return;
                    const response=await fetch('/phone-media/evidence', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,
                        revision:d.revision,account,verified_on,quality,viewed:true})});
                    message.textContent=response.ok ? ' Backup check recorded.' : ' Could not record the check.';
                }));
                document.querySelectorAll('button[data-tags]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, tags=prompt('Enter comma-separated tags');
                    if (tags === null) return;
                    const response=await fetch('/phone-media/tags', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,tags})});
                    row.querySelector('.message').textContent=response.ok ? ' Tags saved. Reload to view.' : ' Could not save tags.';
                }));
                document.querySelectorAll('button[data-feedback]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset;
                    const response=await fetch('/phone-media/feedback', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,
                        profile:b.dataset.feedback,decision:'candidate'})});
                    row.querySelector('.message').textContent=response.ok ? ' Candidate recorded.' : ' Could not record candidate.';
                }));
                document.querySelectorAll('button[data-skip]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset;
                    const response=await fetch('/phone-media/feedback', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,
                        profile:b.dataset.skip,decision:'skip'})});
                    row.querySelector('.message').textContent=response.ok ? ' Preference recorded.' : ' Could not record preference.';
                }));</script>""")

    @router.get('/phone-media/candidates', response_class=HTMLResponse)
    def candidates(profile: str = 'personal'):
        from .analysis import technical_candidates
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        if profile not in ('personal', 'business'):
            raise HTTPException(400, 'Choose personal or business')
        items = technical_candidates(catalogue.search(limit=100), catalogue)
        rows = ''.join(f"<li>{html.escape(item['name'])} · {item['technical_score']}/100 · "
                       f"{html.escape(item['coverage'])} · sample {item['sample_time']:.1f}s"
                       f"<br>{html.escape(item['reason'])}</li>" for item in items)
        preferences = catalogue.tag_preferences(profile)
        tag_rows = ''.join(f"<li>{html.escape(tag)} · {weight:+d}</li>" for tag, weight in preferences.items())
        return ("<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Technical suggestions</title><h1>Technical suggestions</h1>"
                "<p>Based on exposure and edge detail in up to three preview frames. "
                "These scores do not measure creative or personal value.</p><ol>" +
                (rows or '<li>No cached previews available.</li>') +
                "</ol><h2>Feedback patterns</h2><p>Tags with at least two decisions are shown for "
                f"{html.escape(profile)}. They do not change ranking or trigger transfers.</p><ul>" +
                (tag_rows or '<li>Not enough tagged feedback yet.</li>') +
                "</ul><p><a href='/phone-media/candidates?profile=personal'>Personal</a> · "
                "<a href='/phone-media/candidates?profile=business'>Business</a> · "
                "<a href='/phone-media'>Back to Phone Media</a></p>")

    @router.post('/phone-media/review')
    def review(body: Review, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').review_item(
                body.device, body.volume, body.media_id, body.revision, body.decision)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
        return {'saved': True}

    @router.post('/phone-media/import')
    def import_previews(body: ImportBundle, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        path = Path(body.path).resolve()
        if not path.is_relative_to(content_root.resolve()) or not path.is_file() or path.suffix.lower() != '.zip':
            raise HTTPException(400, 'Choose a ZIP file in the content folder')
        from .bundle import import_bundle
        try:
            return import_bundle(Catalogue(root / 'Metadata' / 'catalogue.sqlite'), path,
                                 root / '.Temporary' / 'Previews')
        except (OSError, ValueError, KeyError):
            raise HTTPException(400, 'Invalid preview bundle') from None

    @router.post('/phone-media/describe')
    def describe(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        try:
            catalogue.asset_revision(body.device, body.volume, body.media_id, body.revision)
        except ValueError:
            raise HTTPException(409, 'Asset changed or unavailable') from None
        frames = catalogue.frames(body.device, body.volume, body.media_id)
        if not frames:
            raise HTTPException(404, 'Preview unavailable')
        from .analysis import describe_preview
        try:
            indices = sorted({0, len(frames) // 2, len(frames) - 1})
            cached = {entry['sample_time']: entry['description']
                      for entry in catalogue.frame_descriptions(body.device, body.volume,
                                                                 body.media_id, body.revision)
                      if entry['model'] == 'qwen3-vl:4b-instruct'}
            for index in indices:
                frame = frames[index]
                if frame['sample_time'] not in cached:
                    result = describe_preview(frame['path'], root / '.Temporary' / 'Previews')
                    cached[frame['sample_time']] = result['description']
                    catalogue.save_frame_description(body.device, body.volume, body.media_id, body.revision,
                                                     frame['sample_time'], result['description'], 'qwen3-vl:4b-instruct')
            catalogue.set_description(body.device, body.volume, body.media_id, body.revision,
                                      cached[frames[indices[0]]['sample_time']])
        except (OSError, ValueError, RuntimeError):
            raise HTTPException(503, 'Local description unavailable') from None
        return {'saved': True}

    @router.post('/phone-media/evidence')
    def evidence(body: Evidence, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').record_evidence(
                body.device, body.volume, body.media_id, body.revision,
                {'account': body.account, 'verified_on': body.verified_on,
                 'quality': body.quality, 'viewed': body.viewed})
        except ValueError:
            raise HTTPException(400, 'Invalid evidence or changed asset') from None
        return {'saved': True}

    @router.post('/phone-media/tags')
    def tags(body: Tags, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').set_tags(
                body.device, body.volume, body.media_id, body.revision, body.tags)
        except ValueError:
            raise HTTPException(409, 'Asset changed or unavailable') from None
        return {'saved': True}

    @router.post('/phone-media/feedback')
    def feedback(body: Feedback, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').save_feedback(
                body.device, body.volume, body.media_id, body.revision, body.profile, body.decision)
        except ValueError:
            raise HTTPException(409, 'Asset changed or unavailable') from None
        return {'saved': True}

    @router.get('/phone-media/frame')
    def frame(device: str, volume: str, media_id: str, sample_time: float):
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        matches = [f for f in catalogue.frames(device, volume, media_id)
                   if f['sample_time'] == sample_time]
        if not matches:
            raise HTTPException(404, 'Preview unavailable')
        cache = (root / '.Temporary' / 'Previews').resolve()
        path = Path(matches[0]['path']).resolve()
        if not path.is_relative_to(cache) or not path.is_file():
            raise HTTPException(404, 'Preview unavailable')
        return FileResponse(path, media_type='image/jpeg', headers={'Cache-Control': 'no-store'})
    return router
