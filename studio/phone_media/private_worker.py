"""Isolated local editor for selected phone media.

Only local editing routes are exposed. The regular studio's cloud-capable and
entertainment routes are not reachable through this app.
"""
import os
import re
from pathlib import Path

base = Path(os.environ.get('PHONE_MEDIA_CONTENT_ROOT',
                          os.environ.get('STUDIO_CONTENT_ROOT', r'D:\Social Contents'))).resolve()
phone_root = base / 'Phone Media'
os.environ['STUDIO_CONTENT_ROOT'] = str(phone_root)
os.environ['STUDIO_ROOT'] = str(phone_root / 'Metadata' / 'PrivateStudio')
os.environ['OLLAMA_NO_CLOUD'] = '1'
os.environ['STUDIO_PRIVATE_WORKER'] = '1'

from fastapi import Request
from fastapi.responses import JSONResponse
from studio.app import app

ALLOWED = {
    'GET': [
        r'/health', r'/projects', r'/projects/[^/]+',
        r'/media/[^/]+/analysis', r'/media/[^/]+/file',
        r'/story/voices',
        r'/jobs/[^/]+', r'/jobs/[^/]+/preview', r'/jobs/[^/]+/files/[^/]+',
    ],
    'POST': [
        r'/projects', r'/projects/[^/]+/edits', r'/media/import-local',
        r'/narrations/local',
        r'/media/[^/]+/analyze', r'/media/[^/]+/scenes', r'/media/[^/]+/transcribe',
        r'/jobs/[^/]+/revise', r'/jobs/[^/]+/approve',
    ],
}


@app.middleware('http')
async def restrict_private_routes(request: Request, call_next):
    host = request.headers.get('host', '').lower()
    if host not in ('127.0.0.1:8767', 'localhost:8767', 'testserver'):
        return JSONResponse({'detail': 'Local access only'}, status_code=403)
    origin = request.headers.get('origin')
    if origin and origin not in ('http://127.0.0.1:8767', 'http://localhost:8767'):
        return JSONResponse({'detail': 'Cross-origin access denied'}, status_code=403)
    if not any(re.fullmatch(pattern, request.url.path) for pattern in ALLOWED.get(request.method, [])):
        return JSONResponse({'detail': 'Route unavailable in private phone studio'}, status_code=403)
    if request.method == 'POST' and request.url.path == '/projects':
        try:
            body = await request.json()
            if body.get('profile') not in ('personal', 'business'):
                raise ValueError('Unsupported profile')
        except (ValueError, AttributeError):
            return JSONResponse({'detail': 'Choose a personal or business project'}, status_code=403)
    return await call_next(request)
