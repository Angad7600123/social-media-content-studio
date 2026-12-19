"""Prepare or execute one authorized synthetic GPT -> Gemini -> n8n edit."""
import argparse
from contextlib import closing
import hashlib
import getpass
import json
import os
from pathlib import Path
import sqlite3
import sys
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import urlopen

from studio.gemini_review import review_video
from studio.project_entry import request


def main():
    parser = argparse.ArgumentParser(description='Run one synthetic Content Studio pilot')
    parser.add_argument('--project-id', required=True)
    parser.add_argument('--media-id', required=True)
    parser.add_argument('--brief', required=True)
    parser.add_argument('--request-id', required=True)
    parser.add_argument('--model', required=True, help='Approved Gemini video-understanding model ID')
    parser.add_argument('--approved-sha256', required=True, help='Fingerprint of the synthetic clip reviewed for this request')
    parser.add_argument('--confirm-live', action='store_true', help='Only use after explicit approval of both model calls and clip transfer')
    parser.add_argument('--draft-stdin', action='store_true', help='Use an existing JSON draft from standard input instead of calling Codex')
    args = parser.parse_args()
    worker = 'http://127.0.0.1:8765'
    project_id = quote(args.project_id, safe='')
    media_id = quote(args.media_id, safe='')
    project = request('GET', worker + '/projects/' + project_id)
    analysis = request('GET', worker + '/media/' + media_id + '/analysis')
    with urlopen(worker + '/media/' + media_id + '/file', timeout=60) as source:
        video = source.read(10 * 1024 * 1024 + 1)
    fingerprint = hashlib.sha256(video).hexdigest()
    if fingerprint != args.approved_sha256:
        raise ValueError('The selected media does not match the approved fingerprint')
    if len(video) > 10 * 1024 * 1024:
        raise ValueError('The first-run clip is larger than 10 MiB')
    manifest = {'project_id': args.project_id, 'media_id': args.media_id,
                'sha256': fingerprint, 'duration_seconds': analysis['duration'],
                'brief': args.brief, 'writer': 'signed-in Codex CLI',
                'reviewer': 'Gemini Developer API', 'gemini_model': args.model,
                'steps': ['Codex draft', 'Gemini video review', 'save observations', 'n8n shared edit', 'preview review']}
    if not args.confirm_live:
        print(json.dumps({'status': 'prepared', 'request': manifest}, indent=2, ensure_ascii=False))
        return
    api_key = os.environ.get('GEMINI_API_KEY')
    if not api_key and sys.stdin.isatty():
        api_key = getpass.getpass('Gemini API key (not displayed): ')
    if not api_key:
        raise ValueError('Set GEMINI_API_KEY privately before the approved live run')
    if len(args.request_id) > 112:
        raise ValueError('The request ID must be at most 112 characters')
    runtime = Path(os.environ.get('STUDIO_ROOT', str(Path.home() / 'Documents' / 'n8n' / 'studio-data')))
    database = runtime / 'studio.sqlite'
    if not database.is_file():
        raise ValueError('Studio database is missing; set STUDIO_ROOT to the running worker data directory')
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS first_run_attempts (request_id TEXT PRIMARY KEY, status TEXT NOT NULL)')
        try:
            db.execute('INSERT INTO first_run_attempts(request_id,status) VALUES (?,?)', (args.request_id, 'started'))
        except sqlite3.IntegrityError:
            raise ValueError('This request was already started. Inspect its project and provider usage before any retry.') from None
    if args.draft_stdin:
        draft = json.load(sys.stdin)
        if not isinstance(draft, dict) or not isinstance(draft.get('expected_visual'), str):
            raise ValueError('Existing draft must include expected_visual')
    else:
        draft = request('POST', worker + '/creative-draft', {'brief': args.brief})
    print(json.dumps({'stage': 'draft_completed', 'draft': draft}, ensure_ascii=False), flush=True)
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute('UPDATE first_run_attempts SET status=? WHERE request_id=?', ('gemini_started', args.request_id))
    review = review_video(video, model=args.model, api_key=api_key, asset_id=args.media_id,
                          asset_sha256=fingerprint, shot_id='first-run-shot',
                          expected=draft['expected_visual'], authorized=True)
    print(json.dumps({'stage': 'review_completed', 'observations':
                      [item.model_dump() for item in review.observations]}, ensure_ascii=False), flush=True)
    batch = request('POST', worker + '/projects/' + project_id + '/visual-observations',
                    {'request_id': args.request_id + '-review', 'project_version': project['version'],
                     'observations': [item.model_dump() for item in review.observations]})
    result = {'draft': draft, 'observation_batch': batch['id'],
              'observations': [item.model_dump() for item in review.observations]}
    if any(item.severity in ('blocking', 'uncertain') for item in review.observations):
        result['status'] = 'review_required'
    else:
        edit = {'request_id': args.request_id + '-edit',
                'clips': [{'media_id': args.media_id, 'start': 0, 'end': analysis['duration']}],
                'transition': 'cut'}
        result['edit'] = request('POST', 'http://127.0.0.1:5678/webhook/content-studio/project-edit',
                                 {'project_id': args.project_id, 'edit': edit})
        result['status'] = 'preview_queued'
    with closing(sqlite3.connect(database, timeout=30)) as db, db:
        db.execute('UPDATE first_run_attempts SET status=? WHERE request_id=?', (result['status'], args.request_id))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except (ValueError, PermissionError, RuntimeError, OSError, URLError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
