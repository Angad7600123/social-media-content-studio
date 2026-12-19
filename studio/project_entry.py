"""Codex-facing entry to the local studio and the n8n project edit workflow."""
import argparse
import json
import sys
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
    args = parser.parse_args()
    worker = 'http://127.0.0.1:8765'
    if args.command == 'list':
        result = request('GET', worker + '/projects')
    elif args.command == 'show':
        result = request('GET', worker + '/projects/' + quote(args.project_id, safe=''))
    elif args.command == 'create':
        result = request('POST', worker + '/projects', {
            'request_id': args.request_id, 'title': args.title,
            'profile': args.profile, 'brief': args.brief})
    else:
        with open(args.edit_file, encoding='utf-8-sig') as source:
            edit_body = json.load(source)
        result = request('POST', 'http://127.0.0.1:5678/webhook/content-studio/project-edit',
                         {'project_id': args.project_id, 'edit': edit_body})
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
