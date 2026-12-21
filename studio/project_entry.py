"""Codex-facing entry to the local studio and the n8n project edit workflow."""
import argparse
import json
import os
import math
import re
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


def validate_private_edit(body):
    allowed = {'request_id', 'clips', 'transition', 'transition_duration', 'framing',
               'photo_motion', 'burn_captions', 'narration_media_id',
               'narration_start', 'narration_gain', 'source_audio_gain',
               'music_media_id', 'music_gain', 'loudness_target_lufs'}
    if not isinstance(body, dict) or set(body) - allowed:
        raise ValueError('Private edits accept only the documented edit fields')
    if not isinstance(body.get('request_id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', body['request_id']):
        raise ValueError('Use a generic private edit request ID')
    clips = body.get('clips')
    if not isinstance(clips, list) or not 1 <= len(clips) <= 30:
        raise ValueError('Choose one to thirty clips')
    for clip in clips:
        if not isinstance(clip, dict) or set(clip) != {'media_id', 'start', 'end'}:
            raise ValueError('A clip must contain only its media ID, start and end')
        if not isinstance(clip['media_id'], str) or not re.fullmatch(r'[a-f0-9-]{36}', clip['media_id']):
            raise ValueError('Use a private Studio media ID')
        for name in ('start', 'end'):
            if isinstance(clip[name], bool) or not isinstance(clip[name], (int, float)) or not math.isfinite(clip[name]):
                raise ValueError('Clip times must be finite numbers')
    if body.get('transition', 'cut') not in ('cut', 'fade', 'xfade'):
        raise ValueError('Choose a cut, fade, or xfade transition')
    if body.get('framing', 'fit') not in ('fit', 'fill'):
        raise ValueError('Choose fit or fill framing')
    for name in ('photo_motion', 'burn_captions'):
        if name in body and not isinstance(body[name], bool):
            raise ValueError('Boolean options must be true or false')
    for name in ('narration_media_id', 'music_media_id'):
        media_ref = body.get(name)
        if media_ref is not None and (not isinstance(media_ref, str) or not re.fullmatch(r'[a-f0-9-]{36}', media_ref)):
            raise ValueError('Use a private Studio media ID')
    for name in ('transition_duration', 'narration_start', 'narration_gain',
                 'source_audio_gain', 'music_gain', 'loudness_target_lufs'):
        if name in body and body[name] is not None and (
            isinstance(body[name], bool) or not isinstance(body[name], (int, float))
            or not math.isfinite(body[name])
        ):
            raise ValueError('Audio and timing settings must be finite numbers')
    return body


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
    prepare = commands.add_parser('prepare', help='Register and analyse local videos or photos in a file or folder')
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
        if private:
            content_root = Path(os.environ.get('PHONE_MEDIA_CONTENT_ROOT',
                                os.environ.get('STUDIO_CONTENT_ROOT', r'D:\Social Contents'))).resolve()
            if not Path(args.edit_file).resolve().is_relative_to(content_root):
                raise ValueError('Choose a private edit file in the content folder')
        with open(args.edit_file, encoding='utf-8-sig') as source:
            edit_body = json.load(source)
        if private:
            edit_body = validate_private_edit(edit_body)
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
        supported_types = {'.mp4', '.mov', '.m4v', '.mkv', '.webm', '.jpg', '.jpeg', '.png', '.webp', '.heic', '.heif'}
        paths = sorted((p for p in path.iterdir() if p.is_file() and p.suffix.lower() in supported_types),
                       key=lambda p: p.name.casefold()) if path.is_dir() else [path]
        if not paths or len(paths) > 30:
            raise ValueError('Select between one and 30 local videos or photos')
        result = []
        for source in paths:
            if source.suffix.lower() not in supported_types:
                raise ValueError('Select a supported video or photo')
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
