"""Offline, byte-preserving reader for the configured Git object stores."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / 'upstream.lock'
GUIDE = 'docs/review-scope.md'
TABLE = ROOT / 'skills/delivery-mode/principles.md'
NATIVE = {name: f'skills/{name}/SKILL.md' for name in ('automate-me','poteto-mode')}
REPOS = ('pstack', 'superpowers', 'mattpocock-skills')
sys.path.insert(0, str(ROOT/'tools'))
import environment as env
GIT, ENV = env.GIT, env.ENV


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def snapshot():
    h = hashlib.sha256()
    files = [LOCK, ROOT/GUIDE, *ROOT.glob('tools/**/*.py'), *ROOT.glob('adapters/**/*'), *ROOT.glob('skills/**/*')]
    for p in sorted(files):
        if p.is_file() and p.suffix in ('.py', '.md', '.yaml', '.lock'):
            h.update(str(p.relative_to(ROOT)).encode() + b'\0' + hashlib.sha256(p.read_bytes()).digest())
    return h.hexdigest()


def git(repo, *args):
    require(repo in REPOS, 'unknown repository')
    return env.local_git(env.locate(repo), *args)


def unique(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), 'duplicate JSON key')
    return result


def load(path=None):
    path = LOCK if path is None else path
    data = json.loads(path.read_bytes(), object_pairs_hook=unique)
    require(data['schema'] == 1 and set(data['sources']) == set(REPOS), 'invalid sources')
    for repo, source in data['sources'].items():
        require(source['origin'] == env.origin(repo), 'unexpected origin')
        require(re.fullmatch('[0-9a-f]{40}', source['commit']), 'full SHA required')
    return data


def tree(repo, commit):
    require(re.fullmatch('[0-9a-f]{40}', commit), 'invalid revision')
    require(git(repo, 'cat-file', '-t', commit) == b'commit\n', 'not a commit')
    files = {}
    for row in git(repo, 'ls-tree', '-rz', commit).split(b'\0'):
        if row:
            info, path = row.split(b'\t', 1)
            mode, kind, oid = info.split()
            if mode in (b'100644', b'100755') and kind == b'blob':
                files[path.decode()] = oid.decode()
    return files


def read(repo, files, path):
    require(re.fullmatch(r'skills/[a-z0-9_-]+(?:/[a-z0-9_-]+)*/[A-Za-z0-9_-]+\.md', path)
            and path in files, 'invalid or missing Git path: ' + path)
    return git(repo, 'cat-file', 'blob', files[path])


def select(blob, selector):
    require(selector['version'] == 1, 'unknown selector')
    a, b = (selector[k].encode() for k in ('start', 'end'))
    require(a and b and blob.count(a) == 1 and (b == b'EOF' or blob.count(b) == 1),
            'missing or ambiguous anchor')
    start = blob.index(a)
    stop = len(blob) if b == b'EOF' else blob.index(b)
    require(start < stop, 'reversed anchors')
    return blob[start:stop]


def principles():
    rows = {}
    names = set()
    for line in TABLE.read_text().splitlines():
        if not line.startswith('| ') or line.startswith('| 别名'):
            continue
        alias, zh, signals, condition, path = map(str.strip, line.strip('|').split('|'))
        require(alias not in names and zh not in names and alias != zh and path not in rows,
                'duplicate principle')
        names.update([alias, zh])
        rows[path] = (alias, zh, signals.split(','), condition)
    require(rows, 'empty principle table')
    return rows


def principle_hash(files):
    paths = sorted(p for p in files if re.fullmatch('skills/principle-[^/]+/SKILL.md', p))
    require(set(paths) == set(principles()), 'principle set changed, review mappings')
    return digest(json.dumps([(p, files[p]) for p in paths]).encode())


def verify(data, refresh=None):
    trees = {r: tree(r, src['commit']) for r, src in data['sources'].items()}
    for name, path in NATIVE.items():
        header = read('pstack', trees['pstack'], path).split(b'---',2)
        require(len(header) == 3 and not header[0] and ('name: ' + name).encode() in header[1].splitlines(),
                'unexpected native skill: '+name)
    value = principle_hash(trees['pstack'])
    if refresh == 'pstack':
        data['principles'] = value
    require(value == data['principles'], 'principle set digest mismatch')
    for name, item in data['methods'].items():
        repo = item['source']
        value = digest(select(read(repo, trees[repo], item['path']), item['selector']))
        if refresh == repo:
            item['sha256'] = value
        require(value == item['sha256'], 'fragment mismatch: ' + name)


def guide(name):
    """Return a first-review guide or one independent supplement."""
    text = (ROOT/GUIDE).read_text(encoding='utf-8')
    headings = list(re.finditer(r'^## (.+)$', text, re.M))
    require([h[1] for h in headings] == [
        '生成清单', '核对回执', '轻量审核', '分组与核对', '有条件地复用旧证据', '批次清单'
    ], 'review guide headings changed')
    group, reuse, batch = [h.start() for h in headings[-3:]]
    parts = {'light': text[:group], 'standard': text[:reuse],
             'reuse': text[reuse:batch], 'batch': text[batch:]}
    return parts[name].encode()


def receipt(initial, commit, path, content_digest):
    return digest((initial + ':' + commit + ':' + path + ':' + content_digest).encode())


def fragment(action, name, data, trees, initial):
    if action == 'guide':
        return digest(f'{initial}:guide:{name}'.encode()), guide(name)
    if action == 'method':
        item = data['methods'][name]
        repo, path = item['source'], item['path']
    elif action == 'native':
        repo, path = 'pstack', NATIVE[name]
    else:
        repo = 'pstack'
        matches = [p for p, row in principles().items() if name in row[:2]]
        require(len(matches) == 1, 'unknown principle')
        path = matches[0]
    commit = data['sources'][repo]['commit']
    if repo not in trees:
        trees[repo] = tree(repo, commit)
    files = trees[repo]
    blob = read(repo, files, path)
    if action == 'method':
        blob = select(blob, item['selector'])
        require(digest(blob) == item['sha256'], 'method digest mismatch')
    else:
        require(principle_hash(files) == data['principles'], 'principle digest mismatch')
    token = receipt(initial, commit, path, digest(blob))
    return token, blob


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['guide', 'native', 'method', 'principle', 'route', 'verify', 'snapshot', 'playbook'])
    parser.add_argument('names', nargs='*')
    parser.add_argument('--signal', action='append', default=[])
    parser.add_argument('--seen', action='append', default=[])
    parser.add_argument('--expect')
    args = parser.parse_args()
    initial = snapshot()
    require(not args.expect or args.expect == initial, 'task snapshot changed')
    if args.action == 'playbook':
        require(args.expect == initial and len(args.names) == 1, 'provide one playbook and --expect')
        name = args.names[0]
        require(re.fullmatch('[a-z-]+',name), 'invalid playbook name')
        path = ROOT/'skills/delivery-mode/playbooks'/(name+'.md')
        require(path.resolve()==path and path.is_file(), 'invalid playbook path')
        text = path.read_bytes()
        require(snapshot()==initial, 'task snapshot changed during read')
        header = json.dumps(dict(playbook=name,kit_snapshot=initial)).encode()
        sys.stdout.buffer.write(header+b'\n'+text)
        return
    reading = args.action in ('guide', 'method', 'principle', 'native')
    require(bool(args.names) == reading, 'provide names only for reading commands')
    data = None if args.action == 'guide' else load()
    if args.action == 'snapshot':
        print(initial)
        return
    if args.action == 'verify':
        verify(data)
        print('OK', len(data['methods']), len(principles()))
        return
    if args.action == 'route':
        for alias, zh, signals, condition in principles().values():
            if set(signals).intersection(args.signal):
                print(alias, zh, condition)
        return
    # Validate every selection before emitting any text or read receipts.
    trees, pending, seen = {}, [], set(args.seen)
    for name in dict.fromkeys(args.names):
        token, blob = fragment(args.action, name, data, trees, initial)
        if token not in seen:
            pending.append((name, token, blob))
            seen.add(token)
    require(initial == snapshot(), 'task snapshot changed during read')
    for name, token, blob in pending:
        if len(args.names) > 1:
            sys.stdout.buffer.write(f'\n--- {args.action} {name} ---\n'.encode())
        sys.stdout.buffer.write(blob)
        sys.stdout.buffer.flush()
        print(token, file=sys.stderr)


if __name__ == '__main__':
    try:
        main()
    except (KeyError, TypeError, ValueError, OSError, subprocess.CalledProcessError) as error:
        sys.exit('upstream: ' + str(error))
