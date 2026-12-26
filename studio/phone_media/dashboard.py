"""Opt-in, read-only phone catalogue view in the local Studio."""
import html
import secrets
import base64
import os
import queue
import subprocess
import sys
import threading
import time
import tempfile
import http.client
import json
import uuid
import math
from pathlib import Path
from urllib.parse import urlencode
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, FileResponse
from pydantic import BaseModel, Field
from .catalogue import Catalogue
from .network import validate_receiver_address


def make_router(content_root):
    router = APIRouter()
    root = content_root / 'Phone Media'
    csrf = secrets.token_urlsafe(32)
    session_lock = threading.Lock()
    session_process = None
    session_stop = None
    apk_lock = threading.Lock()
    apk_process = None
    editor_lock = threading.Lock()
    editor_process = None
    batch_lock = threading.Lock()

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

    class Usage(Analyse):
        profile: str = Field(max_length=20)
        status: str = Field(max_length=20)

    class Event(Analyse):
        name: str = Field(max_length=200)

    class ClipEdit(Analyse):
        project_id: str = Field(min_length=36, max_length=36)
        start: float
        end: float
        transition: str = 'cut'

    class TimelineRange(Analyse):
        start: float
        end: float

    class TimelineEdit(BaseModel):
        project_id: str = Field(min_length=36, max_length=36)
        clips: list[TimelineRange] = Field(min_length=1, max_length=30)
        transition: str = 'cut'
        revise_job_id: str | None = Field(default=None, max_length=36)

    class PreviewApproval(BaseModel):
        job_id: str = Field(min_length=36, max_length=36)
        preview_sha256: str = Field(min_length=64, max_length=64)

    class PrivateProject(BaseModel):
        title: str = Field(min_length=1, max_length=200)
        profile: str = Field(max_length=20)
        brief: str = Field(default='', max_length=20000)

    class Session(BaseModel):
        address: str = Field(min_length=7, max_length=15)
        port: int = Field(default=8766, ge=0, le=65535)
        mode: str = Field(default='single', max_length=10)
        device: str | None = Field(default=None, max_length=200)
        volume: str | None = Field(default=None, max_length=200)
        media_id: str | None = Field(default=None, max_length=200)
        revision: str | None = Field(default=None, max_length=200)

    class Device(BaseModel):
        device: str = Field(min_length=1, max_length=200)

    class FolderScan(Device):
        folders: list[str] = Field(min_length=1, max_length=5)

    class AutoStart(BaseModel):
        enabled: bool
        address: str | None = Field(default=None, max_length=15)

    class ApkShare(BaseModel):
        address: str = Field(min_length=7, max_length=15)

    @router.post('/phone-media/share-apk')
    def share_apk(body: ApkShare, request: Request, response: Response):
        nonlocal apk_process
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from ipaddress import ip_address, ip_network
        try:
            address = validate_receiver_address(body.address)
            if ip_address(address) not in ip_network('100.64.0.0/10'):
                raise ValueError('Tailscale address required')
            apk = Path(__file__).resolve().parents[2] / 'android' / 'phone-companion' / 'app' / 'build' / 'outputs' / 'apk' / 'debug' / 'app-debug.apk'
            if not apk.is_file():
                raise ValueError('Build the companion APK first')
        except ValueError:
            raise HTTPException(400, 'Invalid Tailscale address or missing APK') from None
        with apk_lock:
            if apk_process and apk_process.poll() is None:
                raise HTTPException(409, 'A download link is already active')
            try:
                process = subprocess.Popen([sys.executable, '-B', '-m', 'studio.phone_media.apk_delivery',
                    '--address', address, '--apk', str(apk)], cwd=str(Path(__file__).resolve().parents[2]),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                apk_process = process
                output = queue.Queue()
                threading.Thread(target=lambda: output.put(process.stdout.readline().strip()), daemon=True).start()
                url = output.get(timeout=15)
                if not url.startswith('http://' + address + ':'):
                    raise ValueError('Download service unavailable')
                import cv2
                qr = cv2.QRCodeEncoder_create().encode(url)
                qr = cv2.copyMakeBorder(qr, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
                qr = cv2.resize(qr, None, fx=5, fy=5, interpolation=cv2.INTER_NEAREST)
                ok, encoded = cv2.imencode('.png', qr)
                if not ok:
                    raise ValueError('QR unavailable')
                response.headers['Cache-Control'] = 'no-store'
                return {'qr': 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')}
            except (OSError, ValueError, queue.Empty):
                if apk_process and apk_process.poll() is None:
                    apk_process.terminate()
                apk_process = None
                raise HTTPException(503, 'Download service unavailable') from None

    @router.post('/phone-media/request-scan')
    def request_scan(body: Device, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        store = PairedStore(root)
        if not any(entry['device'] == body.device for entry in store.devices()):
            raise HTTPException(404, 'Paired device unavailable')
        try:
            RemoteWork(root).enqueue_scan(body.device)
        except ValueError:
            raise HTTPException(400, 'Invalid device') from None
        return {'queued': True}

    @router.post('/phone-media/request-preview')
    def request_preview(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        if not any(entry['device'] == body.device for entry in PairedStore(root).devices()):
            raise HTTPException(404, 'Paired device unavailable')
        try:
            item = Catalogue(root / 'Metadata' / 'catalogue.sqlite').asset_revision(
                body.device, body.volume, body.media_id, body.revision)
            RemoteWork(root).enqueue_preview(body.device, body.media_id, body.revision, item['size'])
        except ValueError:
            raise HTTPException(409, 'Item changed, unavailable, or request limit reached') from None
        return {'queued': True}

    @router.post('/phone-media/request-all-folders')
    def request_all_folders(body: FolderScan, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        if not any(entry['device'] == body.device for entry in PairedStore(root).devices()):
            raise HTTPException(404, 'Paired device unavailable')
        try:
            RemoteWork(root).enqueue_scan(body.device, scope='all', folders=body.folders)
        except ValueError:
            raise HTTPException(400, 'Invalid device or request limit reached') from None
        return {'queued': True}

    @router.post('/phone-media/request-original')
    def request_original(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .receiver import EXTENSIONS
        from .remote_work import RemoteWork
        if not any(entry['device'] == body.device for entry in PairedStore(root).devices()):
            raise HTTPException(404, 'Paired device unavailable')
        try:
            item = Catalogue(root / 'Metadata' / 'catalogue.sqlite').asset_revision(
                body.device, body.volume, body.media_id, body.revision)
            if item['mime'] not in EXTENSIONS:
                raise ValueError('Unsupported original format')
            RemoteWork(root).enqueue_original(body.device, body.volume, body.media_id, body.revision, item['size'])
        except ValueError:
            raise HTTPException(409, 'Original changed, is unsupported, or cannot be queued') from None
        return {'queued': True}

    @router.post('/phone-media/cancel-requests')
    def cancel_requests(body: Device, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        if not any(entry['device'] == body.device for entry in PairedStore(root).devices()):
            raise HTTPException(404, 'Paired device unavailable')
        RemoteWork(root).cancel_pending(body.device)
        return {'cancelled': True}

    @router.get('/phone-media', response_class=HTMLResponse)
    def index(q: str = '', months: int = 5, profile: str = 'personal', usage: str = '', page: int = 0):
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        try:
            if page < 0 or page > 100000:
                raise ValueError('Invalid page')
            items = catalogue.search(q, profile=profile, usage=usage or None, limit=101, offset=page * 100)
        except (ValueError, PermissionError):
            raise HTTPException(400, 'Invalid profile or usage filter') from None
        has_next = len(items) > 100
        items = items[:100]
        cards = []
        for item in items:
            name = html.escape(item['name'])
            folder = html.escape(item['folder'])
            description = html.escape(item['description'] or '')
            frames = catalogue.frames(item['device'], item['volume'], item['media_id'])
            descriptions = catalogue.frame_descriptions(item['device'], item['volume'],
                                                         item['media_id'], item['revision'])
            transcript = catalogue.transcript(item['device'], item['volume'], item['media_id'], item['revision'])
            scenes = catalogue.scenes(item['device'], item['volume'], item['media_id'], item['revision'])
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
            else:
                preview = ('<p>Preview unavailable or expired. You can request this item’s preview from the phone.</p>'
                           if item['volume'] == 'selection' else '<p>Preview unavailable or expired for this USB-only file.</p>')
            attributes = ' '.join(f'data-{key}="{html.escape(str(item[key]), quote=True)}"'
                                  for key in ('device', 'volume', 'media_id', 'revision'))
            buttons = ''.join(f'<button type="button" data-decision="{decision}">{label}</button> '
                              for decision, label in [('keep', 'Keep'), ('protect', 'Protect'),
                                                      ('unwanted', 'Mark unwanted'), ('later', 'Review later')])
            if frames:
                buttons += '<button type="button" data-analyse="1">Describe sampled frames locally</button> '
            buttons += '<button type="button" data-evidence="1">Record backup check</button> '
            buttons += ('<button type="button" data-tags="1">Edit tags</button> '
                        '<button type="button" data-event="1">Set event</button> '
                        '<button type="button" data-usage="1">Set usage</button> '
                        '<button type="button" data-feedback="personal">Personal candidate</button> '
                        '<button type="button" data-feedback="business">Business candidate</button> '
                        '<button type="button" data-skip="personal">Skip for personal</button> '
                        '<button type="button" data-skip="business">Skip for business</button> ')
            if item['volume'] == 'selection':
                buttons += '<button type="button" data-receive="1">Receive this original</button> '
                buttons += '<button type="button" data-request-original="1">Request this original remotely</button> '
                buttons += '<button type="button" data-request-preview="1">Request preview from phone</button> '
            else:
                buttons += '<span>USB-only file; remote original requests are not available for it.</span> '
            buttons += '<button type="button" data-prepare="1">Prepare for private edit</button> '
            if item['studio_media_id'] or item['photo_path']:
                buttons += '<button type="button" data-clean-stage="1">Clear verified staging copy</button> '
            if item['studio_media_id']:
                buttons += ('<button type="button" data-scenes="1">Detect scenes locally</button> '
                            '<button type="button" data-transcribe="1">Transcribe locally</button> ')
            observed = ''.join(f"<li>{entry['sample_time']:.1f}s · {html.escape(entry['description'])}</li>"
                               for entry in descriptions)
            speech = ''.join(f"<li>{float(entry['start']):.1f}s–{float(entry['end']):.1f}s · "
                             f"{html.escape(str(entry['text']))}</li>" for entry in transcript)
            source_link = (f'<p><a href="http://127.0.0.1:8767/media/{html.escape(item["studio_media_id"], quote=True)}/file">'
                           'Play selected original in private Studio</a></p>' if item['studio_media_id'] else '')
            if item['photo_path']:
                photo_query = urlencode({'device': item['device'], 'volume': item['volume'],
                                         'media_id': item['media_id'], 'revision': item['revision']})
                source_link += f'<p><a href="/phone-media/photo?{html.escape(photo_query, quote=True)}">Open selected original photo</a></p>'
            scene_items = ''
            if scenes and item['studio_media_id']:
                media_id = html.escape(item['studio_media_id'], quote=True)
                scene_items = ''.join(f'<li><a href="http://127.0.0.1:8767/media/{media_id}/file#t={float(scene["start"]):.3f}">'
                                      f'{float(scene["start"]):.1f}s–{float(scene["end"]):.1f}s</a></li>' for scene in scenes)
            edit_controls = ''
            if item['studio_media_id']:
                media_id = html.escape(item['studio_media_id'], quote=True)
                edit_controls = (f'<details><summary>Choose a video range</summary>'
                                 f'<video controls preload="metadata" width="280" src="http://127.0.0.1:8767/media/{media_id}/file"></video>'
                                 '<p>Enter an existing private project ID and the chosen source times in seconds.</p>'
                                 '<input data-project placeholder="Private project ID">'
                                 '<input data-start type="number" min="0" step="0.1" placeholder="Start">'
                                 '<input data-end type="number" min="0" step="0.1" placeholder="End">'
                                 '<select data-transition><option value="cut">Cut</option><option value="fade">Fade to black</option></select>'
                                 '<button type="button" data-edit="1">Create preview</button>'
                                 '<button type="button" data-add-range="1">Add range to timeline</button>'
                                 '<span class="edit-message"></span></details>')
            cards.append(f'<li {attributes}><strong>{name}</strong> · {folder}{preview}<br>{description}'
                         f'<br>Tags {html.escape(item["tags"] or "none")} · Event {html.escape(item["event_name"] or "unassigned")} · {html.escape(profile)} usage {html.escape(item["usage_status"])}'
                         f'<br>Status {html.escape(item["review"] or "pending")} '
                         f'{"· protected" if item["protected"] else ""}<br>{buttons}<span class="message"></span>'
                         + (f'<details><summary>Local frame descriptions</summary><ul>{observed}</ul></details>' if observed else '') +
                         (f'<details><summary>Local speech transcript</summary><ul>{speech}</ul></details>' if speech else '') +
                         (f'<details><summary>Detected scenes</summary><p>Inspect playback before editing.</p><ul>{scene_items}</ul></details>' if scene_items else '') +
                         source_link +
                         edit_controls +
                         f'<details><summary>Original transfer identity</summary>'
                         f'<p>Device <code>{html.escape(str(item["device"]))}</code><br>'
                         f'Volume <code>{html.escape(str(item["volume"]))}</code><br>'
                         f'Media ID <code>{html.escape(str(item["media_id"]))}</code><br>'
                         f'Revision <code>{html.escape(str(item["revision"]))}</code></p></details></li>')
        if not 4 <= months <= 120:
            raise HTTPException(400, 'Choose an archive age between 4 and 120 months')
        report = catalogue.archive_report(months=months)
        progress = catalogue.description_progress('qwen3-vl:4b-instruct')
        scope_status = catalogue.scope_status()
        scope_summary = ''.join(
            f"<li>Camera scope checked {html.escape(entry['reconciled_at'])} UTC · " +
            ("complete for that scan" if entry['complete'] else
             "incomplete because more than 20,000 items were visible") + "</li>"
            for entry in scope_status)
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        from .ui_shell import BASE_CSS, render_nav, time_ago
        import sqlite3
        from contextlib import closing
        paired_devices = PairedStore(root).devices()
        remote_work = RemoteWork(root)
        # Sort paired devices so newest check-in appears first
        paired_with_check = []
        for entry in paired_devices:
            checked = remote_work.last_check(entry['device'])
            paired_with_check.append((checked or 0, entry, checked))
        paired_with_check.sort(key=lambda x: x[0], reverse=True)
        latest_check = paired_with_check[0][2] if paired_with_check else None
        phone_online = bool(latest_check and (time.time() - latest_check) < 300)
        # Read live AI scan summary cleanly (read-only)
        scan_summary = {'state': 'idle', 'analysed': 0, 'indexed': 0, 'pending': 0, 'pct': 0, 'message': 'No scan started yet'}
        usb_db = root / 'Metadata' / 'usb-review.sqlite'
        if usb_db.is_file():
            try:
                with closing(sqlite3.connect(usb_db.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as rdb:
                    row = rdb.execute('SELECT state,indexed,message FROM run_status WHERE id=1').fetchone()
                    st_counts = dict(rdb.execute('SELECT state,COUNT(*) FROM items GROUP BY state').fetchall())
                    if row:
                        idx_n = row[1] or 0
                        an_n = st_counts.get('analysed', 0)
                        scan_summary = {
                            'state': row[0] or 'idle',
                            'indexed': idx_n,
                            'analysed': an_n,
                            'pending': st_counts.get('pending', 0),
                            'pct': int(round(an_n * 100 / idx_n)) if idx_n else 0,
                            'message': row[2] or '',
                        }
            except sqlite3.Error:
                pass
        def last_check_label(checked):
            if not checked:
                return 'Never checked in'
            return f"{time_ago(checked)} ({time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime(checked))})"
        paired_items = ''
        for idx, (_, entry, checked) in enumerate(paired_with_check):
            dev_counts = remote_work.counts(entry['device'])
            is_latest = idx == 0 and bool(checked)
            recent = bool(checked and (time.time() - checked) < 300)
            badge = ("<span class='pm-pill ok'>● Active now</span>" if recent
                     else "<span class='pm-pill info'>Latest check-in</span>" if is_latest
                     else "<span class='pm-pill off'>Older / inactive</span>")
            req_pill = (f"<span class='pm-pill warn'>{dev_counts['pending']} queued</span>" if dev_counts['pending']
                        else "<span class='pm-pill off'>No scan queued</span>")
            short_id = entry['device'][:8] + '…' + entry['device'][-4:]
            chips = ''.join(
                f"<label class='pm-chip'><input type='checkbox' data-scan-folder='{folder}'> {folder}</label>"
                for folder in ('Camera', 'Screenshots', 'Downloads', 'Messaging', 'Other')
            )
            paired_items += (
                f"<li class='pm-device{' latest' if is_latest else ''}'>"
                f"<div class='pm-device-head'>"
                f"<div><strong>{'Primary Phone' if is_latest else 'Paired Phone'}</strong> "
                f"<code>{html.escape(short_id)}</code> {badge} {req_pill}</div>"
                f"<span class='pm-muted'>Last check-in: <strong>{html.escape(last_check_label(checked))}</strong></span>"
                f"</div>"
                f"<div class='pm-muted'>Requests: {dev_counts['pending']} queued · {dev_counts['completed']} completed · {dev_counts['expired']} expired</div>"
                f"<div class='pm-chips'>{chips}</div>"
                f"<div class='pm-actions'>"
                f"<button type='button' class='primary' data-request-all='{html.escape(entry['device'], quote=True)}'>Request selected folders</button>"
                f"<button type='button' data-request-scan='{html.escape(entry['device'], quote=True)}'>Request Camera only</button>"
                f"<button type='button' data-cancel-requests='{html.escape(entry['device'], quote=True)}'>Cancel queued</button>"
                f"<button type='button' class='danger' data-unpair='{html.escape(entry['device'], quote=True)}'>Revoke access</button>"
                f"</div></li>"
            )
        held = sum(i['size'] for i in report['items'] if i['reason'] in
                   ('protected', 'review pending', 'uncertain date', 'unavailable',
                    'held for project, offline access or unsupported media', 'held for unwanted-media review'))
        counts = {}
        for item in report['items']:
            counts[item['reason']] = counts.get(item['reason'], 0) + 1
        breakdown = ''.join(f'<li>{html.escape(reason)} · <strong>{count}</strong> items</li>'
                            for reason, count in sorted(counts.items()))
        profile_options = ''.join(f"<option value='{value}'{' selected' if profile == value else ''}>{label}</option>"
                                  for value, label in [('personal', 'Personal'), ('business', 'Business')])
        usage_options = ''.join(f"<option value='{value}'{' selected' if usage == value else ''}>{label}</option>"
                                for value, label in [('', 'All usage'), ('unused', 'Unused'), ('editing', 'Editing'),
                                                     ('used', 'Used'), ('published', 'Published')])
        paging = []
        for target, label in ((page - 1, '← Previous'), (page + 1, 'Next →')):
            if target >= 0 and (target < page or has_next):
                query = urlencode({'q': q, 'profile': profile, 'usage': usage, 'months': months, 'page': target})
                paging.append(f"<a class='pm-btn' href='/phone-media?{html.escape(query, quote=True)}'>{label}</a>")
        phone_pill = ("<span class='pm-pill ok'>● Connected</span>" if phone_online
                      else "<span class='pm-pill off'>● Idle</span>" if latest_check
                      else "<span class='pm-pill warn'>● Waiting</span>")
        scan_pill_cls = ('ok' if scan_summary['state'] == 'complete'
                         else 'info' if scan_summary['state'] == 'analysing'
                         else 'warn' if scan_summary['state'] == 'waiting' else 'off')
        return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                f"<title>Phone Media · Content Studio</title><style>{BASE_CSS}</style></head><body>"
                + render_nav('overview') +
                "<main class='pm-wrap'>"
                "<div class='pm-kpis'>"
                f"<div class='pm-kpi'><div class='pm-kpi-label'>Catalogue Items</div>"
                f"<div class='pm-kpi-value'>{len(report['items'])}</div>"
                f"<div class='pm-kpi-sub'>{progress['described']} / {progress['total']} AI-described</div></div>"
                f"<div class='pm-kpi'><div class='pm-kpi-label'>Phone Sync</div>"
                f"<div class='pm-kpi-value' style='font-size:1.2rem;margin:8px 0 4px'>{phone_pill}</div>"
                f"<div class='pm-kpi-sub'>Last seen: {html.escape(time_ago(latest_check))} · {len(paired_devices)} paired</div></div>"
                f"<div class='pm-kpi'><div class='pm-kpi-label'>AI Scan Progress</div>"
                f"<div class='pm-kpi-value'>{scan_summary['analysed']} / {scan_summary['indexed']}</div>"
                f"<progress class='pm-bar' max='100' value='{scan_summary['pct']}'></progress>"
                f"<div class='pm-kpi-sub'><span class='pm-pill {scan_pill_cls}'>{html.escape(scan_summary['state'])}</span> · {scan_summary['pending']} pending</div></div>"
                f"<div class='pm-kpi'><div class='pm-kpi-label'>Held for Review</div>"
                f"<div class='pm-kpi-value'>{held / 1024**3:.2f} GiB</div>"
                f"<div class='pm-kpi-sub'>Originals stay safe on phone</div></div>"
                "</div>"
                "<div class='pm-grid-2'>"
                "<div class='pm-card pm-hero-card featured'>"
                "<div><h2>Smart Review</h2>"
                "<p class='pm-muted'>Fastest way to sort photos &amp; videos. Local AI learns from your Keep / Unwanted clicks, stacks similar shots, and supports Undo.</p></div>"
                "<div><a class='pm-btn primary' href='/phone-media/smart-review'>Open Smart Review →</a></div></div>"
                "<div class='pm-card pm-hero-card'>"
                "<div><h2>AI Scan Progress</h2>"
                "<p class='pm-muted'>See exactly what the laptop AI has checked over Tailscale or USB, filter screenshots/documents/blurry shots, and monitor live ETA.</p></div>"
                f"<div><a class='pm-btn' href='/phone-media/usb-review'>View AI Scan Progress →</a> "
                f"<span class='pm-muted' style='margin-left:6px'>{html.escape(scan_summary['message'][:70])}</span></div></div>"
                "</div>"
                "<section class='pm-card'>"
                "<div style='display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap'>"
                "<div><h2>Paired Phone &amp; Sync</h2>"
                "<p class='pm-muted'>With Companion v0.8+, your phone <strong>automatically connects over USB ADB when plugged in</strong> (fastest, no Tailscale needed) and seamlessly falls back to <strong>Tailscale</strong> when unplugged or on mobile data.</p></div>"
                "<div class='pm-actions' style='margin:0'>"
                "<button type='button' id='usb-connect-btn'>Enable USB Tunnel</button>"
                "<button type='button' id='backup-meta-btn'>Backup &amp; Verify Metadata</button>"
                "<button type='button' id='quick-pair-btn' class='primary'>Pair a Phone (Show QR)</button>"
                "</div></div>"
                "<div style='display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:10px 0 4px'>"
                "<span id='usb-adb-pill' class='pm-pill off'>Checking USB ADB…</span>"
                "<span id='last-transport-pill' class='pm-pill off'>Last transport: —</span>"
                "<span id='usb-backup-msg' class='pm-muted'></span>"
                "</div>"
                "<div id='quick-pair-box' hidden style='margin:12px 0;padding:14px 16px;border:1px solid #b9cef2;border-radius:12px;background:#f5f8ff;display:flex;gap:18px;align-items:center;flex-wrap:wrap'>"
                "<img id='quick-pair-qr' alt='Pairing QR code' width='220' style='background:#fff;padding:8px;border-radius:10px;border:1px solid var(--border)'>"
                "<div style='flex:1;min-width:220px'>"
                "<div style='font-weight:700;font-size:1rem;margin-bottom:4px'>Scan with your S23 Camera</div>"
                "<p class='pm-muted' style='margin:2px 0'>1. Make sure <strong>Tailscale</strong> is ON on your phone.<br>"
                "2. Scan this QR code → tap the link → tap <strong>Pair with laptop</strong>.<br>"
                "3. This one-time code expires after <strong>5 minutes</strong>.</p>"
                "<div id='quick-pair-status' class='pm-muted' style='margin-top:6px'></div>"
                "<details style='margin-top:8px'><summary style='cursor:pointer;font-size:.82rem;font-weight:600'>Show manual code</summary>"
                "<pre id='quick-pair-manual' style='margin-top:6px'></pre></details>"
                "</div></div>"
                f"<ul class='pm-list'>{paired_items or '<li class=\"pm-muted\">No paired phones yet. Click <strong>Pair a Phone (Show QR)</strong> above.</li>'}</ul>"
                "</section>"
                "<div class='pm-grid-2'>"
                "<section class='pm-card'><h2>Local AI Tools</h2>"
                "<p class='pm-muted'>Runs locally on your GPU (sampled previews only; never deletes phone files).</p>"
                "<div class='pm-actions'>"
                "<button type='button' id='describe-batch'>Describe up to 5 previews</button>"
                "<button type='button' id='classify-batch'>Group by content type</button>"
                "<button type='button' id='classify-stop' disabled>Stop grouping</button>"
                "<a class='pm-btn' href='/phone-media/ai-groups'>AI Groups →</a></div>"
                "<p class='pm-muted'><span id='describe-batch-message'></span> <span id='classify-batch-message'></span></p></section>"
                "<section class='pm-card'><h2>Quick Browse</h2>"
                "<p class='pm-muted'>Jump straight to duplicates, dates, time clusters, or technical checks.</p>"
                "<div class='pm-actions'>"
                "<a class='pm-btn' href='/phone-media/similar'>Similar shots</a>"
                "<a class='pm-btn' href='/phone-media/dates'>By date</a>"
                "<a class='pm-btn' href='/phone-media/events'>Events</a>"
                "<a class='pm-btn' href='/phone-media/candidates'>Technical flags</a>"
                "<a class='pm-btn' href='/phone-media/review-suggestions'>Media review</a></div></section>"
                "</div>"
                "<details class='pm-card'><summary>Connect, update phone, or receiver settings</summary><div class='pm-body'>"
                "<p class='pm-muted'>Use your Tailscale IPv4 (e.g. <code>100.94.134.46</code>) or local Wi-Fi IPv4.</p>"
                "<div class='pm-filter-row'>"
                "<input id='listen-address' placeholder='Laptop IPv4, e.g. 100.94.134.46' size='30'>"
                "<button type='button' id='start-preview'>Receive previews</button>"
                "<button type='button' id='start-paired' class='primary'>Start paired receiver</button>"
                "<button type='button' id='stop-session' class='danger'>Stop connection</button></div>"
                "<pre id='session-info'></pre><img id='session-qr' alt='Connection QR code' width='240' hidden>"
                "<div class='pm-actions' style='margin-top:12px'>"
                "<button type='button' id='share-apk'>Share app update over Tailscale</button>"
                "<button type='button' id='enable-autostart'>Auto-start receiver with Studio</button>"
                "<button type='button' id='disable-autostart'>Disable auto-start</button>"
                "<span id='apk-info' class='pm-muted'></span> <span id='autostart-info' class='pm-muted'></span></div>"
                "<img id='apk-qr' alt='App update QR code' width='240' hidden>"
                "<hr style='border:0;border-top:1px solid var(--border);margin:14px 0'>"
                "<div class='pm-filter-row'><input id='bundle-path' placeholder='Import preview ZIP path' size='40'>"
                "<button id='import-bundle' type='button'>Import previews</button><span id='import-message' class='pm-muted'></span></div>"
                "<h3>Camera scope history</h3><ul class='pm-muted'>" +
                (scope_summary or '<li>No Camera scope check recorded yet.</li>') + "</ul></div></details>"
                "<details class='pm-card'><summary>Reel Editor &amp; Export Tools</summary><div class='pm-body'>"
                "<div class='pm-actions'>"
                "<button type='button' id='start-editor'>Start private editor</button>"
                "<button type='button' id='create-project'>Create private project</button>"
                "<span id='editor-info' class='pm-muted'></span></div>"
                "<details id='timeline' class='pm-card' style='margin-top:12px'><summary>Multi-clip timeline</summary><div class='pm-body'>"
                "<div class='pm-filter-row'>"
                "<input id='timeline-project' placeholder='Private project ID'>"
                "<input id='timeline-revision' placeholder='Prior job ID (optional)'>"
                "<select id='timeline-transition'><option value='cut'>Cut</option><option value='fade'>Fade to black</option></select>"
                "<button type='button' id='timeline-submit' class='primary'>Create preview</button>"
                "<span id='timeline-message' class='pm-muted'></span></div>"
                "<ol id='timeline-items'></ol></div></details>"
                "<details class='pm-card'><summary>Approve an exact preview</summary><div class='pm-body'>"
                "<div class='pm-filter-row'>"
                "<input id='approve-job' placeholder='Preview job ID'>"
                "<input id='approve-hash' placeholder='Preview SHA-256 fingerprint' size='46'>"
                "<button type='button' id='approve-preview' class='primary'>Approve for export</button>"
                "<button type='button' id='verify-export'>Verify export</button>"
                "<span id='approve-message' class='pm-muted'></span></div></div></details>"
                "</div></details>"
                "<section class='pm-card'><h2>Browse Catalogue</h2>"
                f"<form class='pm-filter-row'><input name='q' value='{html.escape(q, quote=True)}' placeholder='Search name or folder…' size='28'>"
                f"<select name='profile'>{profile_options}</select><select name='usage'>{usage_options}</select>"
                "<button class='primary'>Search</button></form>"
                "<ul class='pm-list'>" + (''.join(cards) or '<li class=\"pm-muted\">No matching media found.</li>') + "</ul>"
                "<div class='pm-actions'>" + ' '.join(paging) + "</div></section>"
                "<details class='pm-card'><summary>Storage Breakdown</summary><div class='pm-body'>"
                f"<p class='pm-muted'>Cutoff {report['cutoff']} · {held / 1024**3:.2f} GiB held for review (no files are deleted).</p>"
                f"<ul>{breakdown}</ul>"
                f"<form class='pm-filter-row'><label>Archive age (months) <input type='number' name='months' min='4' max='120' value='{months}'></label> "
                "<button>Update</button></form></div></details>"
                "<p class='pm-muted' style='text-align:center;margin-top:20px'><a href='/'>← Back to Content Studio</a></p>"
                "</main>"
                f"<script>const token='{csrf}';"
                """let grouping=false;
                document.getElementById('classify-stop').addEventListener('click', () => {
                    grouping=false;
                    document.getElementById('classify-batch-message').textContent=' Stopping after current preview…';
                });
                document.getElementById('classify-batch').addEventListener('click', async (event) => {
                    const button=event.currentTarget, stop=document.getElementById('classify-stop'),
                          message=document.getElementById('classify-batch-message');
                    button.disabled=true; stop.disabled=false; grouping=true;
                    let done=0;
                    try {
                        while (grouping) {
                            message.textContent=` Grouping locally (${done} complete)…`;
                            const response=await fetch('/phone-media/classify-next', {method:'POST',
                                headers:{'X-Phone-Token':token}});
                            if (!response.ok) { message.textContent=` Saved ${done}; local analysis unavailable.`; return; }
                            if (!(await response.json()).saved) break;
                            done++;
                        }
                        message.textContent=` Grouped ${done} preview(s).`;
                    } catch (_) { message.textContent=` Saved ${done}; connection interrupted.`; }
                    finally { grouping=false; button.disabled=false; stop.disabled=true; }
                });
                document.getElementById('describe-batch').addEventListener('click', async (event) => {
                    const button=event.currentTarget, message=document.getElementById('describe-batch-message');
                    button.disabled=true;
                    let done=0;
                    try {
                        for (; done<5; done++) {
                            message.textContent=` Analysing locally (${done}/5)…`;
                            const response=await fetch('/phone-media/describe-next', {method:'POST',
                                headers:{'X-Phone-Token':token}});
                            if (!response.ok) { message.textContent=` Saved ${done}; local analysis unavailable.`; return; }
                            const result=await response.json();
                            if (!result.saved) break;
                        }
                        message.textContent=` Saved ${done} description(s). Reload to see updated progress.`;
                    } catch (_) { message.textContent=` Saved ${done}; connection interrupted.`; }
                    finally { button.disabled=false; }
                });
                document.getElementById('share-apk').addEventListener('click', async () => {
                    const info=document.getElementById('apk-info');
                    info.textContent='Preparing…';
                    const response=await fetch('/phone-media/share-apk', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({address:document.getElementById('listen-address').value})});
                    if (!response.ok) { info.textContent='Could not share the update. Check Tailscale and the address.'; return; }
                    const result=await response.json();
                    info.textContent='Scan on the phone connected to Tailscale. The link expires after five minutes.';
                    const qr=document.getElementById('apk-qr'); qr.src=result.qr; qr.hidden=false;
                });
                document.querySelectorAll('button[data-request-scan]').forEach(b => b.addEventListener('click', async () => {
                    if (!confirm('Request a Camera preview scan on this paired phone? Originals stay on the phone.')) return;
                    const response=await fetch('/phone-media/request-scan', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:b.dataset.requestScan})});
                    b.textContent=response.ok ? 'Scan requested' : 'Could not request scan';
                }));
                document.querySelectorAll('button[data-request-all]').forEach(b => b.addEventListener('click', async () => {
                    const folders=Array.from(b.closest('li').querySelectorAll('input[data-scan-folder]:checked'), x=>x.dataset.scanFolder);
                    if (!folders.length) { alert('Choose at least one folder category.'); return; }
                    if (!confirm(`Request previews and metadata from these categories: ${folders.join(', ')}? Other may include private albums. Previews are stored temporarily on the laptop; originals are not copied or deleted. Tap Start / Sync on the phone (works on battery, Wi-Fi or mobile data when enabled). The request stays active for 24 hours.`)) return;
                    const response=await fetch('/phone-media/request-all-folders', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:b.dataset.requestAll,folders})});
                    b.textContent=response.ok ? 'Selected-folder scan requested' : 'Could not request scan; cancel any existing folder scan first';
                }));
                document.querySelectorAll('button[data-cancel-requests]').forEach(b => b.addEventListener('click', async () => {
                    const response=await fetch('/phone-media/cancel-requests', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:b.dataset.cancelRequests})});
                    b.textContent=response.ok ? 'Queued requests cancelled' : 'Could not cancel requests';
                }));
                document.querySelectorAll('button[data-request-preview]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset;
                    const response=await fetch('/phone-media/request-preview', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision})});
                    row.querySelector('.message').textContent=response.ok ? ' Preview requested' : ' Could not request preview';
                }));
                document.querySelectorAll('button[data-request-original]').forEach(b => b.addEventListener('click', async () => {
                    if (!confirm('Copy this specific original to the laptop over the paired private connection? It may include location and other metadata. The phone copy stays unchanged. Tap Start / Sync on the phone (needs original-media access; works on battery and mobile data when enabled).')) return;
                    const row=b.closest('li'), d=row.dataset;
                    const response=await fetch('/phone-media/request-original', {method:'POST',
                        headers:{'Content-Type':'application/json','X-Phone-Token':token},
                        body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision})});
                    row.querySelector('.message').textContent=response.ok ? ' Original requested' : ' Original request unavailable; check the item and phone pairing';
                }));
                document.querySelectorAll('button[data-decision]').forEach(b => b.addEventListener('click', async () => {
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
                async function refreshUsbStatus(){
                    const pill=document.getElementById('usb-adb-pill');
                    const tp=document.getElementById('last-transport-pill');
                    if(!pill||!tp)return;
                    try{
                        const r=await fetch('/phone-media/usb-status',{cache:'no-store'});
                        if(!r.ok)return;
                        const s=await r.json();
                        if(s.connected && s.reverse_active){
                            pill.className='pm-pill ok';
                            pill.textContent=`● USB ADB tunnel active${s.model?` (${s.model})`:''}`;
                        }else if(s.connected){
                            pill.className='pm-pill warn';
                            pill.textContent=`● USB connected${s.model?` (${s.model})`:''} — click Enable USB Tunnel`;
                        }else{
                            pill.className='pm-pill off';
                            pill.textContent='USB ADB disconnected (using Tailscale)';
                        }
                        if(s.last_transport){
                            const lbl=s.last_transport==='usb-adb'?'USB ADB':s.last_transport==='tailscale'?'Tailscale':'LAN';
                            tp.className='pm-pill '+(s.last_transport==='usb-adb'?'ok':'info');
                            tp.textContent=`Last transport: ${lbl}`;
                        }
                    }catch(_){}
                }
                const usbBtn=document.getElementById('usb-connect-btn');
                if(usbBtn){
                    usbBtn.addEventListener('click', async ()=>{
                        const msg=document.getElementById('usb-backup-msg');
                        usbBtn.disabled=true;
                        msg.textContent='Setting up USB ADB reverse tunnel…';
                        try{
                            const res=await fetch('/phone-media/usb-connect',{method:'POST',headers:{'X-Phone-Token':token}});
                            const d=await res.json().catch(()=>({}));
                            msg.textContent=(res.ok && d.reverse_active)?'USB ADB tunnel active! Phone sync will now use USB directly.':(d.connected?'USB phone detected, but tunnel failed. Reconnect cable/USB debugging.':'No authorized USB phone detected.');
                        }catch(_){msg.textContent='Could not check USB ADB.';}
                        finally{usbBtn.disabled=false;refreshUsbStatus();}
                    });
                }
                const bkBtn=document.getElementById('backup-meta-btn');
                if(bkBtn){
                    bkBtn.addEventListener('click', async ()=>{
                        const msg=document.getElementById('usb-backup-msg');
                        bkBtn.disabled=true;
                        msg.textContent='Creating & verifying metadata backup…';
                        try{
                            const res=await fetch('/phone-media/backup-metadata',{method:'POST',headers:{'X-Phone-Token':token}});
                            const d=await res.json().catch(()=>({}));
                            msg.textContent=(res.ok && d.valid)?`Backup verified (${d.files.length} DBs/files saved in Metadata/Backups).`:'Backup failed.';
                        }catch(_){msg.textContent='Backup request failed.';}
                        finally{bkBtn.disabled=false;}
                    });
                }
                refreshUsbStatus();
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
                document.querySelectorAll('button[data-event]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, name=prompt('Event name. Leave empty to clear.');
                    if (name === null) return;
                    const response=await fetch('/phone-media/event', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,name})});
                    row.querySelector('.message').textContent=response.ok ? ' Event saved. Reload to view.' : ' Could not save event.';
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
                }));
                document.querySelectorAll('button[data-usage]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset;
                    const profile=prompt('Account: personal or business');
                    if (!profile) return;
                    const status=prompt('Status: unused, editing, used, or published');
                    if (!status) return;
                    const response=await fetch('/phone-media/usage', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,profile,status})});
                    row.querySelector('.message').textContent=response.ok ? ' Usage recorded. Reload to view.' : ' Could not record usage.';
                }));
                async function startSession(scope, paired=false) {
                    if (!confirm('Open a one-time receiver on this private network address?')) return;
                    const info=document.getElementById('session-info');
                    info.textContent='Starting…';
                    const payload=Object.assign({address:document.getElementById('listen-address').value,
                      mode:paired ? 'paired' : 'single',port:paired ? 8768 : 8766}, scope);
                    const response=await fetch('/phone-media/session', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify(payload)});
                    if (!response.ok) { info.textContent='Could not start. Check the address or stop the previous session.'; return; }
                    const result=await response.json();
                    info.textContent='Address: '+result.address+'\\nCertificate SHA-256: '+result.fingerprint+
                      '\\nCode: '+result.code+(paired ? '\\nThe pairing code expires in five minutes. The receiver stays on until stopped.' :
                      '\\nEnter these in the phone app. The session expires in five minutes.');
                    const qr=document.getElementById('session-qr');
                    if (result.qr) {qr.src=result.qr; qr.hidden=false;} else {qr.hidden=true;}
                }
                document.getElementById('start-preview').addEventListener('click', () => startSession({}));
                document.getElementById('start-paired').addEventListener('click', () => startSession({}, true));
                const quickPairBtn=document.getElementById('quick-pair-btn');
                if(quickPairBtn){
                    quickPairBtn.addEventListener('click', async () => {
                        const box=document.getElementById('quick-pair-box');
                        const statusEl=document.getElementById('quick-pair-status');
                        const qrImg=document.getElementById('quick-pair-qr');
                        const manual=document.getElementById('quick-pair-manual');
                        quickPairBtn.disabled=true;
                        const origText=quickPairBtn.textContent;
                        quickPairBtn.textContent='Generating QR…';
                        statusEl.textContent='Starting fresh Tailscale pairing code…';
                        box.hidden=false;
                        try{
                            const res=await fetch('/phone-media/quick-pair',{method:'POST',headers:{'X-Phone-Token':token}});
                            if(!res.ok){
                                const err=await res.json().catch(()=>({detail:'Could not start pairing receiver'}));
                                statusEl.textContent=err.detail||'Could not start pairing receiver. Is Tailscale ON?';
                                return;
                            }
                            const r=await res.json();
                            if(r.qr){qrImg.src=r.qr;qrImg.hidden=false;}else{qrImg.hidden=true;}
                            manual.textContent='Address: '+r.address+'\\nSHA-256: '+r.fingerprint+'\\nCode: '+r.code;
                            statusEl.textContent='Ready! Listening on '+r.address+' (expires in 5 min).';
                        }catch(_){
                            statusEl.textContent='Connection error while generating pairing QR.';
                        }finally{
                            quickPairBtn.disabled=false;
                            quickPairBtn.textContent=origText;
                        }
                    });
                }
                document.querySelectorAll('button[data-receive]').forEach(b => b.addEventListener('click', () => {
                    const d=b.closest('li').dataset;
                    startSession({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision});
                }));
                document.getElementById('stop-session').addEventListener('click', async () => {
                    await fetch('/phone-media/session/stop', {method:'POST',
                      headers:{'X-Phone-Token':token}});
                    document.getElementById('session-info').textContent='Stop requested. The session will close shortly.';
                    document.getElementById('session-qr').hidden=true;
                });
                document.querySelectorAll('button[data-unpair]').forEach(b => b.addEventListener('click', async () => {
                    if (!confirm('Revoke this phone’s access to the paired receiver?')) return;
                    const response=await fetch('/phone-media/unpair-device', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:b.dataset.unpair})});
                    b.parentElement.textContent=response.ok ? 'Access revoked.' : 'Could not revoke access.';
                }));
                async function configureAutostart(enabled) {
                    if (enabled && !confirm('Start the paired receiver on this private address whenever Studio starts?')) return;
                    const response=await fetch('/phone-media/autostart', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({enabled,address:document.getElementById('listen-address').value || null})});
                    document.getElementById('autostart-info').textContent=response.ok ?
                      (enabled ? ' Enabled for future Studio starts.' : ' Startup disabled. Stop any current connection separately.') :
                      ' Could not save. Pair a phone and check the private address.';
                }
                document.getElementById('enable-autostart').addEventListener('click', () => configureAutostart(true));
                document.getElementById('disable-autostart').addEventListener('click', () => configureAutostart(false));
                document.getElementById('start-editor').addEventListener('click', async () => {
                    const info=document.getElementById('editor-info'); info.textContent=' Starting…';
                    const response=await fetch('/phone-media/editor/start', {method:'POST',
                      headers:{'X-Phone-Token':token}});
                    info.textContent=response.ok ? ' Private editor ready.' : ' Could not start the private editor.';
                });
                document.getElementById('create-project').addEventListener('click', async () => {
                    const title=prompt('Project title'); if (!title) return;
                    const profile=prompt('Account: personal or business'); if (!profile) return;
                    const brief=prompt('Goal, feel, approximate length, and whether you want narration') || '';
                    const info=document.getElementById('editor-info');
                    const response=await fetch('/phone-media/editor/project', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({title,profile,brief})});
                    if (!response.ok) {info.textContent=' Could not create the private project.';return;}
                    const project=await response.json();
                    info.textContent=' Private project ID: '+project.id;
                });
                document.querySelectorAll('button[data-prepare],button[data-clean-stage]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, message=row.querySelector('.message');
                    const cleanup=b.hasAttribute('data-clean-stage');
                    if (!confirm(cleanup ? 'Remove the temporary staging copy after checking all linked copies?' :
                        'Prepare this verified original in the private editor?')) return;
                    message.textContent=cleanup ? ' Checking copies…' : ' Preparing…';
                    const response=await fetch(cleanup ? '/phone-media/editor/cleanup' : '/phone-media/editor/prepare',
                      {method:'POST', headers:{'Content-Type':'application/json','X-Phone-Token':token},
                       body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision})});
                    if (!response.ok) {message.textContent=' Could not complete. Check that the private editor and verified transfer are available.';return;}
                    const result=await response.json();
                    message.textContent=cleanup ? ' Staging copy cleared.' :
                      (result.kind==='photo' ? ' Photo saved. Reload to view.' : ' Prepared. Media ID: '+result.id+'. Reload to play.');
                }));
                document.querySelectorAll('button[data-scenes],button[data-transcribe]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), d=row.dataset, message=row.querySelector('.message');
                    const transcribe=b.hasAttribute('data-transcribe');
                    if (!confirm(transcribe ? 'Transcribe the selected video locally?' : 'Detect scenes in the selected video locally?')) return;
                    message.textContent=' Processing locally…';
                    const response=await fetch(transcribe ? '/phone-media/editor/transcribe' : '/phone-media/editor/scenes',
                      {method:'POST', headers:{'Content-Type':'application/json','X-Phone-Token':token},
                       body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision})});
                    message.textContent=response.ok ? ' Finished. Reload to view.' : ' Local processing unavailable.';
                }));
                const timeline=[];
                function showTimeline() {
                    const list=document.getElementById('timeline-items'); list.textContent='';
                    timeline.forEach((clip,index) => {
                        const li=document.createElement('li');
                        li.textContent=clip.name+' · '+clip.start+'–'+clip.end+'s ';
                        for (const [label,delta] of [['↑',-1],['↓',1],['Remove',0]]) {
                            const button=document.createElement('button'); button.type='button'; button.textContent=label;
                            button.onclick=() => {
                                if (!delta) timeline.splice(index,1);
                                else {const target=index+delta; if(target>=0 && target<timeline.length)
                                  [timeline[index],timeline[target]]=[timeline[target],timeline[index]];}
                                showTimeline();
                            }; li.appendChild(button);
                        } list.appendChild(li);
                    });
                }
                document.querySelectorAll('button[data-add-range]').forEach(b => b.addEventListener('click', () => {
                    const row=b.closest('li'), panel=b.closest('details'), d=row.dataset;
                    const first=panel.querySelector('[data-start]').value, last=panel.querySelector('[data-end]').value;
                    const start=Number(first), end=Number(last);
                    if (!first || !last || !Number.isFinite(start) || !Number.isFinite(end) || start<0 || end<=start || timeline.length>=30) {
                        panel.querySelector('.edit-message').textContent=' Enter a valid range, up to 30 clips.'; return;
                    }
                    timeline.push({device:d.device,volume:d.volume,media_id:d.media_id,revision:d.revision,
                      start,end,name:row.querySelector('strong').textContent});
                    showTimeline(); document.getElementById('timeline').open=true;
                }));
                document.getElementById('timeline-submit').addEventListener('click', async () => {
                    const project_id=document.getElementById('timeline-project').value.trim();
                    const prior=document.getElementById('timeline-revision').value.trim();
                    const message=document.getElementById('timeline-message');
                    if (!project_id || !timeline.length) {message.textContent=' Enter a project ID and add ranges.';return;}
                    if (!confirm(prior ? 'Create a revision with these ranges?' : 'Create a preview with these ranges?')) return;
                    message.textContent=' Starting…';
                    const clips=timeline.map(({name,...clip}) => clip);
                    const response=await fetch('/phone-media/editor/timeline', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({project_id,clips,transition:document.getElementById('timeline-transition').value,
                        revise_job_id:prior || null})});
                    if (!response.ok) {message.textContent=' Could not start. Check ranges and project.';return;}
                    const result=await response.json(); message.textContent=' Job '+result.id+'. ';
                    const link=document.createElement('a');
                    link.href='http://127.0.0.1:8767/jobs/'+encodeURIComponent(result.id);
                    link.textContent='Check status'; message.appendChild(link);
                    const preview=document.createElement('a');
                    preview.href='http://127.0.0.1:8767/jobs/'+encodeURIComponent(result.id)+'/preview';
                    preview.textContent=' Open preview when ready'; message.appendChild(preview);
                });
                document.getElementById('approve-preview').addEventListener('click', async () => {
                    const job_id=document.getElementById('approve-job').value.trim();
                    const preview_sha256=document.getElementById('approve-hash').value.trim();
                    const message=document.getElementById('approve-message');
                    if (!job_id || !/^[a-f0-9]{64}$/.test(preview_sha256)) {
                        message.textContent=' Enter the job ID and current preview fingerprint.'; return;
                    }
                    if (!confirm('Have you reviewed this exact preview and do you approve exporting it?')) return;
                    const response=await fetch('/phone-media/editor/approve', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({job_id,preview_sha256})});
                    message.textContent=response.ok ? ' Export started. Check the job status.' : ' Approval was not accepted. Review the current preview and fingerprint.';
                });
                document.getElementById('verify-export').addEventListener('click', async () => {
                    const job_id=document.getElementById('approve-job').value.trim();
                    const preview_sha256=document.getElementById('approve-hash').value.trim();
                    const message=document.getElementById('approve-message');
                    const response=await fetch('/phone-media/editor/verify-export', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({job_id,preview_sha256})});
                    if (!response.ok) {message.textContent=' Export is not ready or does not match.';return;}
                    const result=await response.json();
                    message.textContent=' Verified local file: '+result.path;
                });
                document.querySelectorAll('button[data-edit]').forEach(b => b.addEventListener('click', async () => {
                    const row=b.closest('li'), panel=b.closest('details'), d=row.dataset;
                    const project_id=panel.querySelector('[data-project]').value;
                    const start=Number(panel.querySelector('[data-start]').value);
                    const end=Number(panel.querySelector('[data-end]').value);
                    const transition=panel.querySelector('[data-transition]').value;
                    const message=panel.querySelector('.edit-message');
                    if (!project_id || !panel.querySelector('[data-start]').value || !panel.querySelector('[data-end]').value || end<=start) {
                        message.textContent=' Enter a project and valid times.'; return;
                    }
                    if (!confirm('Send this selected range to the private editor for a preview?')) return;
                    message.textContent=' Starting preview…';
                    const response=await fetch('/phone-media/editor/edit', {method:'POST',
                      headers:{'Content-Type':'application/json','X-Phone-Token':token},
                      body:JSON.stringify({device:d.device,volume:d.volume,media_id:d.media_id,
                        revision:d.revision,project_id,start,end,transition})});
                    if (!response.ok) {message.textContent=' Could not start the preview.';return;}
                    const result=await response.json();
                    message.textContent=' Job '+result.id+'. ';
                    const link=document.createElement('a');
                    link.href='http://127.0.0.1:8767/jobs/'+encodeURIComponent(result.id);
                    link.textContent='Check status';
                    message.appendChild(link);
                    const preview=document.createElement('a');
                    preview.href='http://127.0.0.1:8767/jobs/'+encodeURIComponent(result.id)+'/preview';
                    preview.textContent=' Open preview when ready';
                    message.appendChild(preview);
                }));</script>""")

    @router.get('/phone-media/candidates', response_class=HTMLResponse)
    def candidates(profile: str = 'personal', use_feedback: bool = False, offset: int = 0):
        from .analysis import technical_candidates
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        if profile not in ('personal', 'business'):
            raise HTTPException(400, 'Choose personal or business')
        if offset < 0 or offset > 10_000_000:
            raise HTTPException(400, 'Invalid page offset')
        page = catalogue.search(limit=100, offset=offset)
        items = technical_candidates(page, catalogue)
        preferences = catalogue.tag_preferences(profile)
        for item in items:
            tags = [tag.strip() for tag in item['tags'].split(',') if tag.strip()]
            weights = [preferences[tag] for tag in tags if tag in preferences]
            adjustment = round(sum(weights) / len(weights)) if use_feedback and weights else 0
            item['display_score'] = min(100, max(0, item['technical_score'] + adjustment))
        if use_feedback:
            items.sort(key=lambda item: item['display_score'], reverse=True)
        rows = ''.join(f"<li>{html.escape(item['name'])} · {item['display_score']}/100 "
                       f"(technical {item['technical_score']}) · "
                       f"{html.escape(item['coverage'])} · sample {item['sample_time']:.1f}s"
                       f"<br>{html.escape(item['reason'])}</li>" for item in items)
        tag_rows = ''.join(f"<li>{html.escape(tag)} · {weight:+d}</li>" for tag, weight in preferences.items())
        page_query = urlencode({'profile': profile, 'use_feedback': str(use_feedback).lower()})
        navigation = (f"<a href='/phone-media/candidates?{page_query}&amp;offset={max(0, offset - 100)}'>Previous page</a> · " if offset else '')
        if len(page) == 100:
            navigation += f"<a href='/phone-media/candidates?{page_query}&amp;offset={offset + 100}'>Next page</a> · "
        return ("<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Technical suggestions</title><h1>Technical suggestions</h1>"
                f"<p>Based on exposure and edge detail in up to three preview frames for catalogue items {offset + 1}–{offset + len(page)}. "
                "Scores are ordered within this page. "
                "These scores do not measure creative or personal value.</p><ol>" +
                (rows or '<li>No cached previews available.</li>') +
                "</ol><h2>Feedback patterns</h2><p>Tags with at least two decisions are shown for "
                f"{html.escape(profile)}. The optional adjustment averages matching tag weights. "
                "It does not trigger transfers.</p><ul>" +
                (tag_rows or '<li>Not enough tagged feedback yet.</li>') +
                f"</ul><p>Feedback adjustment is {'on for this view' if use_feedback else 'off'} · "
                f"<a href='/phone-media/candidates?profile={html.escape(profile)}&amp;offset={offset}&amp;use_feedback={'false' if use_feedback else 'true'}'>"
                f"{'Show technical order' if use_feedback else 'Preview feedback-adjusted order'}</a></p>"
                f"<p>{navigation}<a href='/phone-media/candidates?profile=personal'>Personal</a> · "
                "<a href='/phone-media/candidates?profile=business'>Business</a> · "
                "<a href='/phone-media'>Back to Phone Media</a></p>")

    @router.get('/phone-media/usb-review/progress')
    def usb_review_progress():
        from contextlib import closing
        import sqlite3
        database = root / 'Metadata' / 'usb-review.sqlite'
        if not database.is_file():
            return {'state': 'not started'}
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            current = db.execute('SELECT state,indexed,skipped,updated,message FROM run_status WHERE id=1').fetchone()
            if not current:
                return {'state': 'not started'}
            row = db.execute('''SELECT COUNT(*) AS total,
                COALESCE(SUM(state='analysed'),0) AS analysed,COALESCE(SUM(state='pending'),0) AS pending,
                COALESCE(SUM(state='unavailable'),0) AS unavailable,
                COALESCE(SUM(state='analysed' AND mime LIKE 'image/%'),0) AS photos,
                COALESCE(SUM(state='analysed' AND mime LIKE 'video/%'),0) AS videos,
                COALESCE(SUM(state='analysed' AND (category IN ('document','screen') OR issues!='[]')),0) AS flagged
                FROM items''').fetchone()
            values = dict(row)
        now = int(time.time())
        values.update({'state': current['state'], 'message': current['message'], 'indexed': current['indexed'],
                       'skipped': current['skipped'], 'updated': current['updated'], 'eta_seconds': None})
        values['processed'] = values['analysed'] + values['unavailable']
        values['percent'] = round(100 * values['processed'] / values['total'], 2) if values['total'] else 0
        progress = root / 'Metadata' / 'usb-progress.sqlite'
        if current['state'] == 'analysing' and now - current['updated'] < 300 and progress.is_file():
            try:
                with closing(sqlite3.connect(progress.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
                    samples = db.execute('''SELECT recorded,analysed FROM samples WHERE recorded>=?
                        ORDER BY recorded''', (now - 1800,)).fetchall()
                if len(samples) >= 2:
                    elapsed = samples[-1][0] - samples[0][0]
                    completed = samples[-1][1] - samples[0][1]
                    if elapsed >= 30 and completed >= 2:
                        values['eta_seconds'] = int(values['pending'] * elapsed / completed)
            except (OSError, sqlite3.Error):
                pass
        return values

    @router.get('/phone-media/usb-review', response_class=HTMLResponse)
    def usb_review(view: str = 'flagged', offset: int = 0):
        if view not in ('flagged', 'all', 'documents', 'screens', 'quality', 'unavailable') or not 0 <= offset <= 10000000:
            raise HTTPException(400, 'Invalid review selection')
        from contextlib import closing
        import sqlite3
        database = root / 'Metadata' / 'usb-review.sqlite'
        if not database.is_file():
            return '<h1>USB AI review</h1><p>No USB review has been started.</p><a href="/phone-media">Back</a>'
        query = {
            'all': '1=1', 'flagged': "(category IN ('document','screen') OR issues != '[]')",
            'documents': "category='document'", 'screens': "category='screen'", 'quality': "issues != '[]'",
            'unavailable': '1=1'
        }[view]
        item_state = 'unavailable' if view == 'unavailable' else 'analysed'
        with closing(sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=10)) as db:
            db.row_factory = sqlite3.Row
            current = db.execute('SELECT state,indexed,skipped,updated,message FROM run_status WHERE id=1').fetchone()
            counts = {r['state']: r['count'] for r in db.execute('SELECT state,COUNT(*) AS count FROM items GROUP BY state')}
            items = [dict(r) for r in db.execute(f'''SELECT device,media_id,revision,android_id,name,folder_path,mime,
                category,issues,samples,error FROM items WHERE state=? AND {query}
                ORDER BY added DESC,android_id DESC LIMIT 101 OFFSET ?''', (item_state, offset))]
        if current:
            updated = time.strftime('%Y-%m-%d %H:%M:%S UTC', time.gmtime(current['updated']))
            progress = (f"Status: {html.escape(current['state'])}; indexed {current['indexed']}; "
                        f"analysed {counts.get('analysed', 0)}; pending {counts.get('pending', 0)}; "
                        f"unavailable {counts.get('unavailable', 0)}; metadata rows skipped {current['skipped']}. "
                        f"Last update {updated}. {html.escape(current['message'])}")
        else:
            progress = 'No review status recorded.'
        rows = []
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        for item in items[:100]:
            if item_state == 'unavailable':
                reason = ('The local AI could not assess the preview.' if item['error'] == 'AI could not assess the sampled preview'
                          else 'Preview could not be generated or the file changed. It may be unsupported, incomplete or inaccessible.')
                rows.append(f"<li>{html.escape(item['name'])} · {html.escape(item['folder_path'])}<br>"
                    f'{html.escape(reason)} The AI has not assessed it.</li>')
                continue
            issues = json.loads(item['issues'] or '[]')
            samples = json.loads(item['samples'] or '[]')
            tags = ', '.join(issues) if issues else 'No obvious quality issue flagged'
            if item['category'] in ('document', 'screen'):
                tags += '; may contain important information'
            search = urlencode({'q': item['name']})
            volume = 'selection' if item['android_id'] >= 0 else 'usb-path'
            available = catalogue.frames(item['device'], volume, item['media_id'])
            if available:
                frame_query = urlencode({'device': item['device'], 'volume': volume, 'media_id': item['media_id'],
                                         'sample_time': available[0]['sample_time']})
                preview = f"<img loading='lazy' width='160' src='/phone-media/frame?{html.escape(frame_query, quote=True)}' alt='Sampled preview'><br>"
            else:
                preview = 'Preview expired or unavailable.<br>'
            rows.append(f"<li>{preview}<a href='/phone-media?{html.escape(search, quote=True)}'>{html.escape(item['name'])}</a> "
                f"· {html.escape(item['folder_path'])}<br>AI category: {html.escape(item['category'])}; "
                f"{html.escape(tags)}. {len(samples)} sampled frame(s).</li>")
        from .ui_shell import BASE_CSS, render_nav
        links = ''.join(f"<a href='/phone-media/usb-review?view={v}' class='{'active' if view == v else ''}'>{label}</a>" for v, label in
                        [('flagged','Flagged'),('all','All analysed'),('documents','Documents'),
                         ('screens','Screenshots'),('quality','Quality issues'),
                         ('unavailable','Could not analyse')])
        navigation = (f"<a class='pm-btn' href='/phone-media/usb-review?view={view}&amp;offset={max(0,offset-100)}'>← Previous</a>" if offset else '')
        if len(items) > 100:
            navigation += f"<a class='pm-btn' href='/phone-media/usb-review?view={view}&amp;offset={offset+100}'>Next →</a>"
        return ("<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>AI Scan Progress · Phone Media</title><style>{BASE_CSS}</style></head><body>"
                + render_nav('scan') +
                "<main class='pm-wrap'>"
                "<section class='pm-card' aria-label='Review progress'>"
                "<div style='display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap'>"
                "<h2 style='margin:0'>AI Scan Progress</h2>"
                "<div class='pm-actions' style='margin:0'>"
                "<button id='usb-stop' class='danger' type='button'>Stop after current item</button>"
                "<a class='pm-btn primary' href='/phone-media/smart-review'>Open Smart Review →</a></div></div>"
                "<p id='usb-progress' style='margin:10px 0 4px;font-weight:600'>" + progress + "</p>"
                "<progress id='usb-bar' class='pm-bar' max='100' value='0' aria-label='Items processed'></progress>"
                "<p id='usb-eta' class='pm-muted'>Calculating an estimate from recent progress…</p>"
                "<span id='usb-message' class='pm-muted'></span></section>"
                "<p class='pm-muted'>AI flags are suggestions, not deletion decisions. Documents and screenshots may be important. Video results cover sampled moments only.</p>"
                f"<div class='pm-tabs'>{links}</div>"
                "<ul class='pm-list'>" + (''.join(rows) or '<li class=\"pm-muted\">No matching analysed media yet.</li>') + "</ul>"
                "<div class='pm-actions'>" + navigation + "</div></main>" + f"<script>const token='{csrf}';" +
                """function showDuration(seconds){
                    const minutes=Math.max(1,Math.ceil(seconds/60));
                    if(minutes<60)return `${minutes} min`;
                    const hours=minutes/60;
                    return hours<48?`${hours.toFixed(1)} hours`:`${(hours/24).toFixed(1)} days`;
                }
                async function updateProgress(){
                    try{
                        const response=await fetch('/phone-media/usb-review/progress',{cache:'no-store'});
                        if(!response.ok)throw new Error('unavailable');
                        const p=await response.json();
                        if(p.state==='not started')return;
                        const age=Math.max(0,Math.floor(Date.now()/1000-p.updated));
                        document.getElementById('usb-bar').value=p.percent;
                        document.getElementById('usb-progress').textContent=
                            `${p.state}: ${p.processed} of ${p.total} processed (${p.percent}%). `+
                            `${p.analysed} analysed (${p.photos} photos, ${p.videos} videos); `+
                            `${p.flagged} flagged for review; ${p.pending} pending; ${p.unavailable} unavailable. `+
                            `${p.message||''} Last update ${age}s ago.`;
                        const eta=document.getElementById('usb-eta');
                        if(p.state==='complete')eta.textContent='Review completed for the indexed items.';
                        else if(p.state==='paused')eta.textContent='Remaining time unavailable while the review is paused.';
                        else if(age>=300)eta.textContent='Worker status is stale; remaining time is unavailable.';
                        else if(p.state==='waiting')eta.textContent='Remaining time unavailable while the review is waiting.';
                        else if(p.state==='indexing')eta.textContent='Finding files; remaining time is not yet available.';
                        else if(p.eta_seconds!==null)eta.textContent=`Estimated remaining time: ${showDuration(p.eta_seconds)} at the recent pace. This can change considerably.`;
                        else eta.textContent='Calculating an estimate; more completed items are needed.';
                    }catch(_){document.getElementById('usb-eta').textContent='Live status unavailable; refresh to retry.';}
                    finally{setTimeout(updateProgress,10000)}
                }
                updateProgress();
                document.getElementById('usb-stop').addEventListener('click',async()=>{
                    const r=await fetch('/phone-media/usb-review/stop',{method:'POST',headers:{'X-Phone-Token':token}});
                    document.getElementById('usb-message').textContent=r.ok?' Stop requested.':' Could not stop.';
                });</script>""")

    @router.post('/phone-media/usb-review/stop')
    def stop_usb_review(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        marker = root / 'Metadata' / 'usb-review.stop'
        if marker.is_symlink():
            raise HTTPException(409, 'Invalid stop marker')
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
        return {'stopping': True}

    @router.get('/phone-media/ai-groups', response_class=HTMLResponse)
    def ai_groups(category: str = 'document', offset: int = 0):
        from .classifications import Classifications, LABELS
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        categories = Classifications(catalogue)
        try:
            items = categories.items(category, offset)
        except ValueError:
            raise HTTPException(400, 'Invalid review selection') from None
        counts = categories.groups()
        links = ' · '.join(f"<a href='/phone-media/ai-groups?category={label}'>{label.title()} ({counts.get(label, 0)})</a>"
                           for label in LABELS)
        rows = []
        for item in items[:100]:
            query = urlencode({key: item[key] for key in ('device', 'volume', 'media_id', 'sample_time')})
            search = urlencode({'q': item['name']})
            has_frame = any(frame['sample_time'] == item['sample_time'] for frame in
                            catalogue.frames(item['device'], item['volume'], item['media_id']))
            preview = (f"<img loading='lazy' width='180' src='/phone-media/frame?{html.escape(query, quote=True)}' alt='Sampled preview'>"
                       if has_frame else 'Analysed preview unavailable or expired; open the item to request it again.')
            rows.append(f"<li>{preview}"
                        f"<br><a href='/phone-media?{html.escape(search, quote=True)}'>{html.escape(item['name'])}</a> · "
                        f"{html.escape(item['folder'])}</li>")
        navigation = ''
        if offset:
            navigation += f"<a href='/phone-media/ai-groups?category={category}&amp;offset={max(0, offset-100)}'>Previous</a> · "
        if len(items) > 100:
            navigation += f"<a href='/phone-media/ai-groups?category={category}&amp;offset={offset+100}'>Next</a> · "
        return ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>AI content groups</title><h1>AI content groups</h1>"
                "<p>These are tentative content types from one sampled frame per item. "
                "Videos may contain other content. Documents and screenshots may be important. "
                "No value or deletion decision is made.</p><p>" + links + '</p><ul>' +
                (''.join(rows) or '<li>No items in this group yet.</li>') + '</ul><p>' + navigation +
                "<a href='/phone-media'>Back to Phone Media</a></p>")

    @router.get('/phone-media/review-suggestions', response_class=HTMLResponse)
    def review_suggestions(offset: int = 0, folder: str = ''):
        from .analysis import review_suggestions as suggest
        if offset < 0 or offset > 10_000_000 or folder not in ('', 'Screenshots', 'Downloads', 'Messaging'):
            raise HTTPException(400, 'Invalid page offset or folder')
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        page = catalogue.search(limit=100, offset=offset, folder=folder or None)
        items = suggest(page, catalogue)
        rows = []
        for item in items:
            query = urlencode({'device': item['device'], 'volume': item['volume'],
                               'media_id': item['media_id'], 'sample_time': item['sample_time']})
            search = urlencode({'q': item['name']})
            reasons = ' '.join(html.escape(reason) for reason in item['reasons'])
            preview = (f'<img loading="lazy" width="180" src="/phone-media/frame?{html.escape(query, quote=True)}" alt="Preview">'
                       if item['sample_time'] is not None else '<span>Preview unavailable</span>')
            rows.append(f'<li>{preview}'
                        f'<br><a href="/phone-media?{html.escape(search, quote=True)}">{html.escape(item["name"])}</a>'
                        f'<p>{reasons}</p></li>')
        folder_query = urlencode({'folder': folder})
        navigation = (f"<a href='/phone-media/review-suggestions?{folder_query}&amp;offset={max(0, offset - 100)}'>Previous page</a> · " if offset else '')
        if len(page) == 100:
            navigation += f"<a href='/phone-media/review-suggestions?{folder_query}&amp;offset={offset + 100}'>Next page</a> · "
        return ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<title>Media review</title><h1>Media review</h1><p>Suggestions from catalogue items {offset + 1}–{offset + len(page)}. "
                "Nothing is removed. Protected and kept items are omitted. Folder labels are not judgments of value.</p>"
                "<p><a href='/phone-media/review-suggestions'>All</a> · "
                "<a href='/phone-media/review-suggestions?folder=Screenshots'>Screenshots</a> · "
                "<a href='/phone-media/review-suggestions?folder=Downloads'>Downloads</a> · "
                "<a href='/phone-media/review-suggestions?folder=Messaging'>Messaging</a></p><ul>" +
                (''.join(rows) or '<li>No review suggestions.</li>') +
                f"</ul><p>{navigation}<a href='/phone-media'>Back to Phone Media</a></p>")

    @router.get('/phone-media/similar', response_class=HTMLResponse)
    def similar():
        from .analysis import similar_previews
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        pairs = similar_previews(catalogue.search(limit=100), catalogue)
        exact = catalogue.exact_matches()
        exact_html = ''.join('<li>' + ' · '.join(html.escape(name) for name in group) + '</li>'
                             for group in exact)
        rows = []
        for pair in pairs[:100]:
            previews = []
            for side in ('first', 'second'):
                item = pair[side]
                frames = catalogue.frames(item['device'], item['volume'], item['media_id'])
                if not frames:
                    continue
                query = urlencode({'device': item['device'], 'volume': item['volume'],
                                   'media_id': item['media_id'], 'sample_time': frames[0]['sample_time']})
                previews.append(f"<figure><img loading='lazy' width='180' src='/phone-media/frame?"
                                f"{html.escape(query, quote=True)}' alt='Preview'><figcaption>"
                                f"{html.escape(item['name'])}</figcaption></figure>")
            rows.append('<li>' + ''.join(previews) + '</li>')
        return ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Similar previews</title><h1>Similar previews</h1>"
                "<h2>Matching selected-file hashes</h2><p>These selected files have matching hashes from "
                "phone-access streams or verified transfers. Original-byte fidelity still needs device verification.</p><ul>" +
                (exact_html or '<li>No matching selected files.</li>') +
                "</ul><h2>Similar previews</h2>"
                "<p>The first 100 items are compared. Similar images are not necessarily duplicates.</p><ol>"
                + (''.join(rows) or '<li>No similar previews found.</li>') +
                "</ol><p><a href='/phone-media'>Back to Phone Media</a></p>")

    @router.get('/phone-media/dates', response_class=HTMLResponse)
    def dates():
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        groups = {}
        for item in catalogue.search(limit=500):
            key = item['captured'] or 'Date unavailable'
            groups.setdefault(key, []).append(item['name'])
        sections = ''.join(f"<h2>{html.escape(str(day))}</h2><ul>" +
                           ''.join(f'<li>{html.escape(name)}</li>' for name in names) + '</ul>'
                           for day, names in groups.items())
        return ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Browse by date</title><h1>Browse by date</h1>"
                "<p>The first 500 items are grouped by supplied capture date. A date group is not necessarily one event.</p>" +
                (sections or '<p>No media in the catalogue.</p>') +
                "<p><a href='/phone-media'>Back to Phone Media</a></p>")

    @router.get('/phone-media/events', response_class=HTMLResponse)
    def events():
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        items = catalogue.search(limit=500)
        named = {}
        for item in items:
            if item['event_name']:
                named.setdefault(item['event_name'], []).append(item['name'])
        named_sections = ''.join(f"<h2>{html.escape(name)} · {len(names)} items</h2><ul>" +
            ''.join(f'<li>{html.escape(item)}</li>' for item in names) + '</ul>'
            for name, names in named.items())
        dated = sorted((item for item in items if item['captured_at_ms'] and not item['event_name']),
                       key=lambda item: item['captured_at_ms'])
        groups = []
        for item in dated:
            if not groups or item['captured_at_ms'] - groups[-1][-1]['captured_at_ms'] > 2 * 60 * 60 * 1000:
                groups.append([])
            groups[-1].append(item)
        sections = []
        for group in reversed(groups):
            heading = html.escape(group[0]['captured'] or 'Date unavailable')
            entries = ''.join(f'<li>{html.escape(item["name"])}</li>' for item in group)
            sections.append(f'<h2>{heading} · {len(group)} items</h2><ul>{entries}</ul>')
        unknown = sum(1 for item in items if not item['captured_at_ms'] and not item['event_name'])
        return ("<!doctype html><meta name='viewport' content='width=device-width,initial-scale=1'>"
                "<title>Time groups</title><h1>Time groups</h1>"
                "<h2>Your events</h2>" + (named_sections or '<p>No named events yet.</p>') +
                "<h2>Suggested time groups</h2><p>Within the first 500 items, unassigned items less than two hours apart are grouped by capture time. "
                "Groups are suggestions and may combine different events.</p>" +
                (''.join(sections) or '<p>No known capture times.</p>') +
                f"<p>{unknown} items have no usable capture time.</p>"
                "<p><a href='/phone-media'>Back to Phone Media</a></p>")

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

    @router.post('/phone-media/classify-next')
    def classify_next(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        if not batch_lock.acquire(blocking=False):
            raise HTTPException(409, 'Local batch already running')
        try:
            from .classifications import Classifications
            from .analysis import classify_preview
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            categories = Classifications(catalogue)
            offset = 0
            while True:
                frames = categories.candidates(limit=500, offset=offset)
                for frame in frames:
                    available = catalogue.frames(frame['device'], frame['volume'], frame['media_id'])
                    if not available:
                        continue
                    frame.update(available[0])
                    try:
                        category = classify_preview(frame['path'], root / '.Temporary' / 'Previews')
                        categories.save(frame, category)
                        return {'saved': True}
                    except (OSError, ValueError, RuntimeError):
                        raise HTTPException(503, 'Local classification unavailable') from None
                if len(frames) < 500:
                    break
                offset += len(frames)
            return {'saved': False}
        finally:
            batch_lock.release()

    @router.post('/phone-media/describe-next')
    def describe_next(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        if not batch_lock.acquire(blocking=False):
            raise HTTPException(409, 'Local batch already running')
        try:
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            from .analysis import describe_preview
            offset = 0
            while True:
                frames = catalogue.undescribed_previews('qwen3-vl:4b-instruct', limit=500, offset=offset)
                for frame in frames:
                    available = catalogue.frames(frame['device'], frame['volume'], frame['media_id'])
                    if not available:
                        continue
                    frame.update(available[0])
                    try:
                        result = describe_preview(frame['path'], root / '.Temporary' / 'Previews')
                        description = result['description'].strip()
                        if not description:
                            raise RuntimeError('Empty model response')
                        catalogue.save_frame_description(frame['device'], frame['volume'], frame['media_id'],
                            frame['revision'], frame['sample_time'], description, 'qwen3-vl:4b-instruct')
                        return {'saved': True}
                    except (OSError, ValueError, RuntimeError):
                        raise HTTPException(503, 'Local description unavailable') from None
                if len(frames) < 500:
                    break
                offset += len(frames)
            return {'saved': False}
        finally:
            batch_lock.release()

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

    @router.post('/phone-media/usage')
    def usage(body: Usage, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').set_usage(
                body.device, body.volume, body.media_id, body.revision, body.profile, body.status)
        except ValueError:
            raise HTTPException(409, 'Invalid usage or changed asset') from None
        return {'saved': True}

    @router.post('/phone-media/event')
    def event(body: Event, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            Catalogue(root / 'Metadata' / 'catalogue.sqlite').set_event(
                body.device, body.volume, body.media_id, body.revision, body.name)
        except ValueError:
            raise HTTPException(409, 'Invalid event or changed asset') from None
        return {'saved': True}

    @router.post('/phone-media/session')
    def start_session(body: Session, request: Request, response: Response):
        nonlocal session_process, session_stop
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            validate_receiver_address(body.address)
            scope = (body.device, body.volume, body.media_id, body.revision)
            if body.mode not in ('single', 'paired') or (body.mode == 'paired' and any(scope)):
                raise ValueError('Invalid connection mode')
            if any(scope) and not all(scope):
                raise ValueError('Incomplete selection')
            if all(scope):
                Catalogue(root / 'Metadata' / 'catalogue.sqlite').asset_revision(*scope)
        except ValueError:
            raise HTTPException(400, 'Invalid address or selection') from None
        with session_lock:
            if session_process and session_process.poll() is None:
                raise HTTPException(409, 'A connection is already active')
            module = 'studio.phone_media.paired_receiver' if body.mode == 'paired' else 'studio.phone_media.receiver'
            command = [sys.executable, '-B', '-m', module,
                       '--address', body.address, '--port', str(body.port),
                       '--content-root', str(content_root)]
            signal_dir = root / 'Metadata' / 'Connections'
            signal_dir.mkdir(parents=True, exist_ok=True)
            if not signal_dir.resolve().is_relative_to(root.resolve()):
                raise HTTPException(400, 'Invalid connection folder')
            fd, signal_name = tempfile.mkstemp(prefix='stop-', suffix='.signal', dir=signal_dir)
            os.close(fd)
            session_stop = Path(signal_name)
            session_stop.unlink()
            command.extend(['--stop-file', str(session_stop)])
            if all(scope):
                for option, value in zip(('device', 'volume', 'id', 'revision'), scope):
                    command.extend(['--original-' + option, value])
            try:
                process = subprocess.Popen(command, cwd=str(Path(__file__).resolve().parents[2]),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                session_process = process
                output = queue.Queue()
                def read_header():
                    output.put([process.stdout.readline().strip() for _ in range(4)])
                threading.Thread(target=read_header, daemon=True).start()
                lines = output.get(timeout=20)
                code_label = 'Pairing code: ' if body.mode == 'paired' else 'One-time code: '
                if not lines[0].startswith('Address: ') or not lines[1].startswith('Certificate SHA-256: ') or not lines[2].startswith(code_label):
                    raise ValueError('Receiver did not start')
                address_value = lines[0].split(': ', 1)[1]
                fingerprint = lines[1].split(': ', 1)[1]
                code = lines[2].split(': ', 1)[1]
                compact_pin = base64.urlsafe_b64encode(bytes.fromhex(fingerprint)).decode('ascii').rstrip('=')
                payload = 'phonemedia://pair?' + urlencode({'h': address_value.removeprefix('https://'),
                                                            'p': compact_pin, 'c': code})
                qr = None
                try:
                    import cv2
                    image = cv2.QRCodeEncoder_create().encode(payload)
                    image = cv2.copyMakeBorder(image, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
                    image = cv2.resize(image, None, fx=5, fy=5, interpolation=cv2.INTER_NEAREST)
                    ok, encoded = cv2.imencode('.png', image)
                    if ok:
                        qr = 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')
                except Exception:
                    pass
                response.headers['Cache-Control'] = 'no-store'
                return {'address': address_value, 'fingerprint': fingerprint, 'code': code,
                        'qr': qr}
            except (OSError, ValueError, queue.Empty):
                if session_process and session_process.poll() is None:
                    session_process.terminate()
                session_process = None
                if session_stop:
                    session_stop.unlink(missing_ok=True)
                    session_stop = None
                raise HTTPException(503, 'Receiver unavailable') from None

    @router.post('/phone-media/quick-pair')
    def quick_pair(request: Request, response: Response):
        nonlocal session_process, session_stop
        import shutil
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        ts_exe = shutil.which('tailscale')
        if not ts_exe and os.name == 'nt':
            cand = Path(os.environ.get('ProgramFiles', r'C:\Program Files')) / 'Tailscale' / 'tailscale.exe'
            if cand.is_file():
                ts_exe = str(cand)
        if not ts_exe:
            raise HTTPException(503, 'Tailscale is not installed')
        try:
            ts_res = subprocess.run([ts_exe, 'ip', '-4'], capture_output=True, text=True, timeout=5, check=True)
            ips = [line.strip() for line in ts_res.stdout.splitlines() if line.strip()]
            if not ips:
                raise ValueError('No Tailscale IPv4')
            address = ips[0]
            validate_receiver_address(address)
        except Exception:
            raise HTTPException(503, 'Tailscale is not connected on this laptop') from None
        with session_lock:
            if session_stop:
                try:
                    session_stop.write_text('stop', encoding='utf-8')
                except OSError:
                    pass
            if session_process and session_process.poll() is None:
                try:
                    session_process.terminate()
                    session_process.wait(timeout=3)
                except Exception:
                    pass
            auto_stop = root / 'Metadata' / 'Pairing' / 'autostart.stop'
            if auto_stop.parent.is_dir():
                try:
                    auto_stop.write_text('stop', encoding='utf-8')
                except OSError:
                    pass
            if os.name == 'nt':
                subprocess.run(
                    ['powershell', '-NoProfile', '-Command',
                     "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -match 'studio\\.phone_media\\.paired_receiver' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"],
                    capture_output=True, timeout=8,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            time.sleep(0.6)
            auto_stop.unlink(missing_ok=True)
            signal_dir = root / 'Metadata' / 'Connections'
            signal_dir.mkdir(parents=True, exist_ok=True)
            fd, signal_name = tempfile.mkstemp(prefix='stop-', suffix='.signal', dir=signal_dir)
            os.close(fd)
            session_stop = Path(signal_name)
            session_stop.unlink()
            command = [sys.executable, '-B', '-m', 'studio.phone_media.paired_receiver',
                       '--address', address, '--port', '8768',
                       '--content-root', str(content_root), '--stop-file', str(session_stop)]
            try:
                process = subprocess.Popen(command, cwd=str(Path(__file__).resolve().parents[2]),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                session_process = process
                output = queue.Queue()
                def read_header():
                    output.put([process.stdout.readline().strip() for _ in range(4)])
                threading.Thread(target=read_header, daemon=True).start()
                lines = output.get(timeout=20)
                if not lines[0].startswith('Address: ') or not lines[1].startswith('Certificate SHA-256: ') or not lines[2].startswith('Pairing code: '):
                    raise ValueError('Receiver did not start')
                address_value = lines[0].split(': ', 1)[1]
                fingerprint = lines[1].split(': ', 1)[1]
                code = lines[2].split(': ', 1)[1]
                compact_pin = base64.urlsafe_b64encode(bytes.fromhex(fingerprint)).decode('ascii').rstrip('=')
                payload = 'phonemedia://pair?' + urlencode({'h': address_value.removeprefix('https://'),
                                                            'p': compact_pin, 'c': code})
                qr = None
                try:
                    import cv2
                    image = cv2.QRCodeEncoder_create().encode(payload)
                    image = cv2.copyMakeBorder(image, 4, 4, 4, 4, cv2.BORDER_CONSTANT, value=255)
                    image = cv2.resize(image, None, fx=5, fy=5, interpolation=cv2.INTER_NEAREST)
                    ok, encoded = cv2.imencode('.png', image)
                    if ok:
                        qr = 'data:image/png;base64,' + base64.b64encode(encoded).decode('ascii')
                except Exception:
                    pass
                response.headers['Cache-Control'] = 'no-store'
                return {'address': address_value, 'fingerprint': fingerprint, 'code': code, 'qr': qr}
            except (OSError, ValueError, queue.Empty):
                if session_process and session_process.poll() is None:
                    session_process.terminate()
                session_process = None
                if session_stop:
                    session_stop.unlink(missing_ok=True)
                    session_stop = None
                raise HTTPException(503, 'Could not start paired receiver') from None

    @router.get('/phone-media/usb-status')
    def usb_status():
        from . import adb_bridge
        info = adb_bridge.status(port=8768)
        meta_path = root / 'Metadata' / 'Pairing' / 'last-transport.json'
        info['last_transport'] = None
        info['last_transport_updated'] = None
        if meta_path.is_file():
            try:
                meta = json.loads(meta_path.read_text(encoding='utf-8'))
                info['last_transport'] = meta.get('transport')
                info['last_transport_updated'] = meta.get('updated')
            except (OSError, ValueError):
                pass
        return info

    @router.post('/phone-media/usb-connect')
    def usb_connect(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from . import adb_bridge
        return adb_bridge.ensure_reverse(port=8768)

    @router.post('/phone-media/backup-metadata')
    def backup_metadata(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .backup import create_backup, verify_backup
        created = create_backup(root)
        verified = verify_backup(created['path'])
        return {'valid': verified['valid'], 'files': verified['files']}

    @router.post('/phone-media/session/stop')
    def stop_session(request: Request):
        nonlocal session_process, session_stop
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        with session_lock:
            if session_process and session_process.poll() is None:
                try:
                    with session_stop.open('x', encoding='utf-8') as signal:
                        signal.write('stop')
                    process, signal_path = session_process, session_stop
                    def cleanup_signal():
                        process.wait()
                        signal_path.unlink(missing_ok=True)
                    threading.Thread(target=cleanup_signal, daemon=True).start()
                except FileExistsError:
                    pass
                except OSError:
                    raise HTTPException(503, 'Could not request stop') from None
            elif session_stop:
                session_stop.unlink(missing_ok=True)
                session_stop = None
            from .receiver_autostart import settings_path
            stop = settings_path(content_root).parent / 'autostart.stop'
            if stop.is_symlink():
                raise HTTPException(400, 'Invalid stop marker')
            try:
                with stop.open('x', encoding='utf-8') as signal:
                    signal.write('stop')
            except FileExistsError:
                pass
        return {'stopped': True}

    @router.post('/phone-media/unpair-device')
    def unpair_device(body: Device, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        store = PairedStore(root)
        store.unpair(body.device)
        RemoteWork(root).clear_device(body.device)
        Catalogue(root / 'Metadata' / 'catalogue.sqlite').revoke_device(body.device)
        if not store.devices():
            from .receiver_autostart import save_settings
            save_settings(content_root, False)
        return {'revoked': True}

    @router.post('/phone-media/autostart')
    def configure_autostart(body: AutoStart, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .receiver_autostart import save_settings
        try:
            save_settings(content_root, body.enabled, body.address)
        except (OSError, ValueError):
            raise HTTPException(400, 'Could not save receiver startup settings') from None
        return {'saved': True}

    def editor_ready():
        connection = http.client.HTTPConnection('127.0.0.1', 8767, timeout=2)
        try:
            connection.request('GET', '/health')
            response = connection.getresponse()
            data = json.loads(response.read(65536))
            return response.status == 200 and Path(data['root']).resolve() == (root / 'Metadata' / 'PrivateStudio').resolve()
        except (OSError, ValueError, KeyError):
            return False
        finally:
            connection.close()

    @router.post('/phone-media/editor/start')
    def start_editor(request: Request):
        nonlocal editor_process
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        with editor_lock:
            if editor_ready():
                return {'ready': True}
            if editor_process and editor_process.poll() is None:
                raise HTTPException(409, 'Private editor is starting')
            env = os.environ.copy()
            env['PHONE_MEDIA_CONTENT_ROOT'] = str(content_root)
            env['STUDIO_PHONE_MEDIA_ENABLED'] = '0'
            try:
                editor_process = subprocess.Popen(
                    [sys.executable, '-B', '-m', 'uvicorn', 'studio.phone_media.private_worker:app',
                     '--host', '127.0.0.1', '--port', '8767'],
                    cwd=str(Path(__file__).resolve().parents[2]), env=env,
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
                for _ in range(100):
                    if editor_process.poll() is not None:
                        break
                    if editor_ready():
                        return {'ready': True}
                    time.sleep(0.2)
            except OSError:
                pass
            if editor_process and editor_process.poll() is None:
                editor_process.terminate()
            editor_process = None
            raise HTTPException(503, 'Private editor unavailable')

    @router.post('/phone-media/editor/project')
    def create_private_project(body: PrivateProject, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        if body.profile not in ('personal', 'business') or not editor_ready():
            raise HTTPException(400, 'Choose a personal or business project and start the editor')
        try:
            env = os.environ.copy()
            env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
            result = subprocess.run([sys.executable, '-B', '-m', 'studio.project_entry', 'create',
                '--request-id', 'phone-' + uuid.uuid4().hex, '--title', body.title,
                '--profile', body.profile, '--brief', body.brief], env=env,
                cwd=str(Path(__file__).resolve().parents[2]), capture_output=True,
                text=True, encoding='utf-8', errors='replace', timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise ValueError('Project creation failed')
            return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise HTTPException(503, 'Private editor unavailable') from None

    def run_private_action(action, body):
        if not editor_ready():
            raise HTTPException(503, 'Start the private editor first')
        env = os.environ.copy()
        env['PHONE_MEDIA_CONTENT_ROOT'] = str(content_root)
        try:
            result = subprocess.run([sys.executable, '-B', '-m', 'studio.phone_media.private_entry',
                action, body.device, body.volume, body.media_id, body.revision],
                cwd=str(Path(__file__).resolve().parents[2]), env=env, capture_output=True,
                text=True, encoding='utf-8', errors='replace', timeout=300,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise ValueError('Private action failed')
            return json.loads(result.stdout)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise HTTPException(409, 'Private action unavailable') from None

    @router.post('/phone-media/editor/prepare')
    def prepare_private(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        result = run_private_action('prepare', body)
        return {'id': result.get('id'), 'kind': result.get('kind', 'video'), 'sha256': result['sha256']}

    @router.post('/phone-media/editor/cleanup')
    def cleanup_private(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        return run_private_action('cleanup-staged', body)

    @router.post('/phone-media/editor/transcribe')
    def transcribe_private(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        return run_private_action('transcribe', body)

    @router.post('/phone-media/editor/scenes')
    def scenes_private(body: Analyse, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        return run_private_action('scenes', body)

    @router.post('/phone-media/editor/edit')
    def edit_private(body: ClipEdit, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            if str(uuid.UUID(body.project_id)) != body.project_id:
                raise ValueError('Invalid project')
            if not math.isfinite(body.start) or not math.isfinite(body.end) or body.start < 0 or body.end <= body.start:
                raise ValueError('Invalid range')
            if body.transition not in ('cut', 'fade'):
                raise ValueError('Invalid transition')
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            transfer = catalogue.get_transfer(body.device, body.volume, body.media_id, body.revision)
            if not transfer['studio_media_id'] or not editor_ready():
                raise ValueError('Prepared video or editor unavailable')
            from .private_entry import managed_record
            if managed_record(root, transfer['studio_media_id'])[1] != transfer['sha256']:
                raise ValueError('Managed original changed')
            from studio.project_entry import request as studio_request
            media = studio_request('GET', 'http://127.0.0.1:8767/media/' +
                                   transfer['studio_media_id'] + '/analysis')
            if body.end > float(media['duration']) + 0.05:
                raise ValueError('Range exceeds source duration')
            folder = (root / 'Edits').resolve()
            if not folder.is_relative_to(root.resolve()):
                raise ValueError('Invalid edit folder')
            folder.mkdir(parents=True, exist_ok=True)
            identifier = uuid.uuid4().hex
            path = folder / (identifier + '.json')
            edit = {'request_id': 'phone-' + identifier,
                    'clips': [{'media_id': transfer['studio_media_id'], 'start': body.start, 'end': body.end}],
                    'transition': body.transition}
            with path.open('x', encoding='utf-8') as output:
                json.dump(edit, output)
            env = os.environ.copy()
            env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
            env['PHONE_MEDIA_CONTENT_ROOT'] = str(content_root)
            result = subprocess.run([sys.executable, '-B', '-m', 'studio.project_entry', 'edit',
                                     body.project_id, str(path)], env=env,
                                    cwd=str(Path(__file__).resolve().parents[2]), capture_output=True,
                                    text=True, encoding='utf-8', errors='replace', timeout=150,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise ValueError('Private edit unavailable')
            job = json.loads(result.stdout)
            return {'id': job['id']}
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired):
            raise HTTPException(409, 'Private edit could not be started') from None

    @router.post('/phone-media/editor/timeline')
    def edit_timeline(body: TimelineEdit, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            if str(uuid.UUID(body.project_id)) != body.project_id or body.transition not in ('cut', 'fade'):
                raise ValueError('Invalid project or transition')
            if not editor_ready():
                raise ValueError('Private editor unavailable')
            from .private_entry import managed_record
            from studio.project_entry import request as studio_request
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            clips = []
            for selected in body.clips:
                if not math.isfinite(selected.start) or not math.isfinite(selected.end) or selected.start < 0 or selected.end <= selected.start:
                    raise ValueError('Invalid range')
                transfer = catalogue.get_transfer(selected.device, selected.volume, selected.media_id, selected.revision)
                media_id = transfer['studio_media_id']
                if not media_id or managed_record(root, media_id)[1] != transfer['sha256']:
                    raise ValueError('Prepared original unavailable or changed')
                info = studio_request('GET', 'http://127.0.0.1:8767/media/' + media_id + '/analysis')
                if selected.end > float(info['duration']) + 0.05:
                    raise ValueError('Range exceeds source duration')
                clips.append({'media_id': media_id, 'start': selected.start, 'end': selected.end})
            if body.revise_job_id:
                if str(uuid.UUID(body.revise_job_id)) != body.revise_job_id:
                    raise ValueError('Invalid revision')
                project = studio_request('GET', 'http://127.0.0.1:8767/projects/' + body.project_id)
                if body.revise_job_id not in {job['id'] for job in project['jobs']}:
                    raise ValueError('Job does not belong to this project')
            folder = (root / 'Edits').resolve()
            if not folder.is_relative_to(root.resolve()):
                raise ValueError('Invalid edit folder')
            folder.mkdir(parents=True, exist_ok=True)
            identifier = uuid.uuid4().hex
            path = folder / (identifier + '.json')
            with path.open('x', encoding='utf-8') as output:
                json.dump({'request_id': 'phone-' + identifier, 'clips': clips,
                           'transition': body.transition}, output)
            env = os.environ.copy()
            env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
            env['PHONE_MEDIA_CONTENT_ROOT'] = str(content_root)
            command = ([sys.executable, '-B', '-m', 'studio.project_entry', 'revise', body.revise_job_id, str(path)]
                       if body.revise_job_id else
                       [sys.executable, '-B', '-m', 'studio.project_entry', 'edit', body.project_id, str(path)])
            result = subprocess.run(command, env=env, cwd=str(Path(__file__).resolve().parents[2]),
                                    capture_output=True, text=True, encoding='utf-8', errors='replace',
                                    timeout=150, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise ValueError('Private edit unavailable')
            return {'id': json.loads(result.stdout)['id']}
        except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired):
            raise HTTPException(409, 'Private timeline could not be started') from None

    @router.post('/phone-media/editor/approve')
    def approve_preview(body: PreviewApproval, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            if str(uuid.UUID(body.job_id)) != body.job_id or not __import__('re').fullmatch(r'[a-f0-9]{64}', body.preview_sha256):
                raise ValueError('Invalid preview fingerprint')
            if not editor_ready():
                raise ValueError('Private editor unavailable')
            env = os.environ.copy()
            env['STUDIO_PHONE_MEDIA_PRIVATE'] = '1'
            result = subprocess.run([sys.executable, '-B', '-m', 'studio.project_entry', 'approve',
                body.job_id, '--preview-sha256', body.preview_sha256], env=env,
                cwd=str(Path(__file__).resolve().parents[2]), capture_output=True, text=True,
                encoding='utf-8', errors='replace', timeout=150,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if result.returncode:
                raise ValueError('Approval rejected')
            return {'id': json.loads(result.stdout)['id']}
        except (OSError, ValueError, KeyError, subprocess.TimeoutExpired):
            raise HTTPException(409, 'Preview approval was not accepted') from None

    @router.post('/phone-media/editor/verify-export')
    def verify_export(body: PreviewApproval, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        try:
            if str(uuid.UUID(body.job_id)) != body.job_id or not __import__('re').fullmatch(r'[a-f0-9]{64}', body.preview_sha256):
                raise ValueError('Invalid fingerprint')
            from studio.project_entry import request as studio_request
            from .transfer import digest_file
            job = studio_request('GET', 'http://127.0.0.1:8767/jobs/' + body.job_id)
            if job['state'] != 'completed' or not job['output']:
                raise ValueError('Export is not ready')
            path = Path(job['output']).resolve(strict=True)
            project_folder = (root / 'projects' / body.job_id).resolve()
            if not project_folder.is_relative_to(root.resolve()) or path != project_folder / 'final.mp4':
                raise ValueError('Unexpected export path')
            if digest_file(path) != body.preview_sha256:
                raise ValueError('Fingerprint mismatch')
            return {'path': str(path), 'sha256': body.preview_sha256}
        except (OSError, ValueError, KeyError, RuntimeError):
            raise HTTPException(409, 'Export is unavailable or does not match') from None

    class BatchReview(BaseModel):
        items: list[Analyse] = Field(min_length=1, max_length=200)
        decision: str = Field(max_length=20)

    class QueueTrash(BaseModel):
        all_unwanted: bool = False
        items: list[Analyse] = Field(default_factory=list, max_length=300)

    embed_lock = threading.Lock()

    @router.get('/phone-media/smart-review', response_class=HTMLResponse)
    def smart_review_page():
        from .smart_review_ui import render_smart_review_page
        return render_smart_review_page(csrf)

    @router.get('/phone-media/smart-review/data')
    def smart_review_data(view: str = 'unwanted', folder: str = '', limit: int = 120):
        if view not in ('unwanted', 'keep', 'uncertain', 'stacks', 'marked_unwanted'):
            raise HTTPException(400, 'Invalid view')
        if folder and folder not in ('Camera', 'Screenshots', 'Downloads', 'Messaging', 'Other', 'Selected'):
            raise HTTPException(400, 'Invalid folder')
        from .smart_ranker import SmartRanker
        from .remote_work import RemoteWork
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        rw = RemoteWork(root)
        queued_keys = rw.queued_trash_keys()
        unw_sum = catalogue.unwanted_summary()
        if view == 'marked_unwanted':
            ranker = SmartRanker(root, catalogue)
            # Get stats cheaply from score_and_group with limit=1
            stats = ranker.score_and_group(view='unwanted', folder=folder or None, limit=1)['stats']
            rows = catalogue.marked_unwanted_items(folder=folder or None, limit=max(1, min(int(limit), 500)))
            items = []
            for r in rows:
                r['reason'] = 'Marked unwanted — double-check before sending to Phone Trash'
                r['p_unwanted'] = 1.0
                r['p_keep'] = 0.0
                r['queued_for_trash'] = (r['device'], r['media_id'], r['revision']) in queued_keys
                items.append(r)
            stats['undo_count'] = catalogue.undo_count()
            stats['trash_queued_count'] = rw.trash_count()
            stats['unwanted_bytes'] = unw_sum['bytes']
            return {'stats': stats, 'items': items, 'stacks': []}
        ranker = SmartRanker(root, catalogue)
        result = ranker.score_and_group(
            view=view,
            folder=folder or None,
            limit=max(1, min(int(limit), 300)),
        )
        result['stats']['undo_count'] = catalogue.undo_count()
        result['stats']['trash_queued_count'] = rw.trash_count()
        result['stats']['unwanted_bytes'] = unw_sum['bytes']
        return result

    @router.post('/phone-media/smart-review/embed')
    def smart_review_embed(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        if not embed_lock.acquire(blocking=False):
            raise HTTPException(409, 'Visual indexing is already running')
        try:
            from .smart_ranker import SmartRanker
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            ranker = SmartRanker(root, catalogue)
            return ranker.embed_missing(limit=25)
        except FileNotFoundError:
            raise HTTPException(503, 'SigLIP 2 model is not installed') from None
        finally:
            embed_lock.release()

    @router.post('/phone-media/smart-review/batch-review')
    def smart_review_batch(body: BatchReview, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        if body.decision not in ('keep', 'protect', 'unwanted', 'later'):
            raise HTTPException(400, 'Invalid decision')
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        batch_id = uuid.uuid4().hex
        saved = 0
        skipped = 0
        for item in body.items:
            try:
                catalogue.review_item(item.device, item.volume, item.media_id, item.revision,
                                      body.decision, batch_id=batch_id)
                saved += 1
            except ValueError:
                skipped += 1
        return {'saved': saved, 'skipped': skipped, 'decision': body.decision,
                'undo_count': catalogue.undo_count()}

    @router.post('/phone-media/smart-review/undo')
    def smart_review_undo(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        return catalogue.undo_last_review()

    @router.post('/phone-media/smart-review/queue-trash')
    def smart_review_queue_trash(body: QueueTrash, request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .paired_receiver import PairedStore
        from .remote_work import RemoteWork
        paired_ids = {d['device'] for d in PairedStore(root).devices()}
        if not paired_ids:
            raise HTTPException(409, 'No paired phone available')
        catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
        rw = RemoteWork(root)
        allowed = {}
        for row in catalogue.marked_unwanted_items(limit=500):
            if row['volume'] == 'selection' and row['device'] in paired_ids:
                allowed[(row['device'], row['media_id'], row['revision'])] = row
        if body.all_unwanted:
            chosen = list(allowed.values())
        else:
            chosen = []
            for item in body.items:
                hit = allowed.get((item.device, item.media_id, item.revision))
                if hit:
                    chosen.append(hit)
        if not chosen:
            return {'queued': 0, 'skipped': 0, 'total_queued': rw.trash_count()}
        res = rw.queue_trash(chosen)
        res['total_queued'] = rw.trash_count()
        return res

    @router.post('/phone-media/smart-review/clear-trash')
    def smart_review_clear_trash(request: Request):
        if (request.headers.get('origin') not in ('http://127.0.0.1:8765', 'http://localhost:8765')
                or not secrets.compare_digest(request.headers.get('x-phone-token', ''), csrf)):
            raise HTTPException(403, 'Invalid request')
        from .remote_work import RemoteWork
        cleared = RemoteWork(root).clear_trash_queue()
        return {'cleared': cleared, 'total_queued': 0}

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

    @router.get('/phone-media/photo')
    def photo(device: str, volume: str, media_id: str, revision: str):
        from .private_entry import photo_record
        try:
            catalogue = Catalogue(root / 'Metadata' / 'catalogue.sqlite')
            transfer = catalogue.get_transfer(device, volume, media_id, revision)
            if not transfer['photo_path']:
                raise ValueError('Photo unavailable')
            path, digest = photo_record(root, transfer['photo_path'])
            if digest != transfer['sha256']:
                raise ValueError('Photo changed')
        except (OSError, ValueError):
            raise HTTPException(404, 'Photo unavailable') from None
        return FileResponse(path, headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
    return router
