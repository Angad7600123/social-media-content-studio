"""Codex-facing entry to the local studio and the n8n project edit workflow."""
import argparse
import json
import os
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


def request(method, url, body=None):
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode('utf-8')
    headers = {'Accept': 'application/json'}
    if data is not None:
        headers['Content-Type'] = 'application/json'
    try:
        with urlopen(Request(url, data=data, headers=headers, method=method), timeout=130) as response:
            return json.load(response)
    except HTTPError as exc:
        detail = exc.read(8192).decode('utf-8', errors='replace')
        raise RuntimeError(f'The studio returned HTTP {exc.code}: {detail}') from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError('The local studio or n8n is unavailable. Start the studio and check the workflow is published.') from exc


def main():
    parser = argparse.ArgumentParser(description='Manage a creative project through the local Content Studio')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('list')
    show = commands.add_parser('show')
    show.add_argument('project_id')
    create = commands.add_parser('create')
    create.add_argument('--request-id', required=True)
    create.add_argument('--title', required=True)
    create.add_argument('--profile', choices=['personal', 'business', 'entertainment'], required=True)
    create.add_argument('--brief', default='')
    edit = commands.add_parser('edit')
    edit.add_argument('project_id')
    edit.add_argument('edit_file', help='UTF-8 JSON file containing the shared edit request')
    revise = commands.add_parser('revise', help='Create a project-linked revision of a preview')
    revise.add_argument('job_id')
    revise.add_argument('edit_file')
    revise.add_argument('--clear-voiceover', action='store_true')
    prepare = commands.add_parser('prepare', help='Register and analyse a local clip or the videos in a folder')
    prepare.add_argument('path')
    commands.add_parser('voices', help='List installed local narration voices')
    narration = commands.add_parser('narrate', help='Generate supplied narration locally without rewriting it')
    narration.add_argument('--request-id', required=True)
    narration.add_argument('--voice', required=True)
    narration.add_argument('--text', required=True)
    narration.add_argument('--rate', type=int, default=0)
    status = commands.add_parser('status', help='Check a preview or export job')
    status.add_argument('job_id')
    approve = commands.add_parser('approve', help='Export the exact preview approved by the user')
    approve.add_argument('job_id')
    approve.add_argument('--preview-sha256', required=True)
    approve.add_argument('--notes', default='Approved in Codex')
    args = parser.parse_args()
    private = os.environ.get('STUDIO_PHONE_MEDIA_PRIVATE') == '1'
    worker = 'http://127.0.0.1:8767' if private else 'http://127.0.0.1:8765'
    if args.command == 'list':
        result = request('GET', worker + '/projects')
    elif args.command == 'show':
        result = request('GET', worker + '/projects/' + quote(args.project_id, safe=''))
    elif args.command == 'create':
        result = request('POST', worker + '/projects', {
            'request_id': args.request_id, 'title': args.title,
            'profile': args.profile, 'brief': args.brief})
    elif args.command == 'edit':
        with open(args.edit_file, encoding='utf-8-sig') as source:
            edit_body = json.load(source)
        if private and edit_body.get('revision_notes'):
            raise ValueError('Private edit notes must not be sent to n8n')
        webhook = 'http://127.0.0.1:5678/webhook/content-studio/project-edit'
        result = request('POST', webhook,
                         {'project_id': ('phone-private-' + args.project_id if private else args.project_id),
                          'edit': edit_body})
    elif args.command == 'revise':
        with open(args.edit_file, encoding='utf-8-sig') as source:
            edit_body = json.load(source)
        url = worker + '/jobs/' + quote(args.job_id, safe='') + '/revise'
        if args.clear_voiceover:
            url += '?clear_voiceover=true'
        result = request('POST', url, edit_body)
    elif args.command == 'prepare':
        path = Path(args.path).resolve()
        video_types = {'.mp4', '.mov', '.m4v', '.mkv', '.webm'}
        paths = sorted((p for p in path.iterdir() if p.is_file() and p.suffix.lower() in video_types),
                       key=lambda p: p.name.casefold()) if path.is_dir() else [path]
        if not paths or len(paths) > 30:
            raise ValueError('Select between one and 30 local videos')
        result = []
        for source in paths:
            if source.suffix.lower() not in video_types:
                raise ValueError('Select a supported video')
            media = request('POST', worker + '/media/import-local', {'path': str(source.resolve())})
            details = request('POST', worker + '/media/' + quote(media['id'], safe='') + '/analyze')
            result.append({'name': source.name, 'media': media, 'analysis': details})
    elif args.command == 'voices':
        result = request('GET', worker + '/story/voices')
    elif args.command == 'narrate':
        result = request('POST', worker + '/narrations/local', {'request_id': args.request_id,
                         'voice': args.voice, 'text': args.text, 'rate': args.rate})
    elif args.command == 'status':
        result = request('GET', worker + '/jobs/' + quote(args.job_id, safe=''))
    else:
        result = request('POST', worker + '/jobs/' + quote(args.job_id, safe='') + '/approve',
                         {'preview_sha256': args.preview_sha256, 'notes': args.notes})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
