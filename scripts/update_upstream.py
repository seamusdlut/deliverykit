"""Inspect updates and promote a reviewed single-repository candidate."""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools'))
import upstream as u

CANDIDATE = u.ROOT / 'upstream.candidate.lock'


def resolve(repo, source, ref):
    if source['policy'] == 'stable-tag':
        require_tag = r'v(\d+)\.(\d+)\.(\d+)'
        tag = re.fullmatch(require_tag, ref)
        u.require(tag, 'expected a final vX.Y.Z tag')
        prev = re.fullmatch(require_tag, source['tag'])
        u.require(tuple(map(int, tag.groups())) >= tuple(map(int, prev.groups())), 'older tag')
        old = u.git(repo, 'rev-parse', 'refs/tags/' + source['tag'] + '^{commit}')
        u.require(old.decode().strip() == source['commit'], 'old tag moved')
        ref = 'refs/tags/' + ref
    else:
        u.require(ref == source['branch'], 'expected local main')
        ref = 'refs/heads/' + ref
    commit = u.git(repo, 'rev-parse', '--verify', ref + '^{commit}').decode().strip()
    u.git(repo, 'merge-base', '--is-ancestor', source['commit'], commit)
    u.git(repo, 'merge-base', '--is-ancestor', commit, 'refs/heads/' + source['branch'])
    return commit


def inspect(repo, active, commit):
    old = active['sources'][repo]['commit']
    changes = u.git(repo, 'diff', '--no-ext-diff', '--no-textconv', '--name-status',
                    '--find-renames', old, commit, '--').decode().splitlines()
    paths = [path for row in changes for path in row.split('\t')[1:]]
    print(json.dumps(dict(source=repo, before=old, after=commit, changes=changes,
          methods=[n for n, m in active['methods'].items()
                   if m['source'] == repo and m['path'] in paths],
          review=[p for p in paths if p.startswith(('skills/', 'agents/', 'mirror-assets/'))],
          notice='检查新依赖、触发和权限变化，未知差异不能视为兼容'), ensure_ascii=False))


def build(repo, ref):
    initial = u.snapshot()
    active = u.load()
    u.verify(active)
    data = copy.deepcopy(active)
    src = data['sources'][repo]
    commit = resolve(repo, src, ref)
    inspect(repo, active, commit)
    src['commit'] = commit
    if src['policy'] == 'stable-tag':
        src['tag'] = ref
    u.verify(data, refresh=repo)
    print('changed fragments:', [n for n, m in data['methods'].items() if m != active['methods'][n]])
    u.require(initial == u.snapshot(), 'active snapshot changed')
    data['promotion'] = dict(base=initial, source=repo, ref=ref)
    return data


def encode(data):
    return (json.dumps(data, indent=2) + '\n').encode()


def replace_lock(data, expected_snapshot):
    """Replace only the lock. Preserve prior bytes for the inverse operation."""
    old = u.LOCK.read_bytes()
    backup = u.ROOT / ('.upgrade-' + u.digest(old))
    if not backup.exists():
        with backup.open('xb') as stream:
            stream.write(old)
    u.require(backup.read_bytes() == old, 'backup mismatch')
    with tempfile.NamedTemporaryFile(dir=u.ROOT, prefix='.upgrade-', delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    try:
        u.require(u.snapshot() == expected_snapshot, 'stale activation')
        os.replace(tmp.name, u.LOCK)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return backup


def activate(path, approved):
    raw = path.read_bytes()
    u.require(approved == u.digest(raw), 'unapproved candidate digest')
    candidate = json.loads(raw, object_pairs_hook=u.unique)
    meta = candidate['promotion']
    u.require(meta['base'] == u.snapshot(), 'stale base')
    expected = build(meta['source'], meta['ref'])
    u.require(encode(expected) == raw, 'candidate differs from single-source reconstruction')
    u.require(expected['sources'] != u.load()['sources'], 'nothing to activate')
    subprocess.run([u.env.PYTHON, '-I', '-B', str(u.ROOT/'tests/check.py'),
                    '--lock', str(path)], check=True)
    u.require(path.read_bytes() == raw and u.snapshot() == meta['base'], 'changed during validation')
    del expected['promotion']
    backup = replace_lock(encode(expected), meta['base'])
    print('previous lock:', backup.name)


def check(repo, remote):
    data = u.load()
    src = data['sources'][repo]
    origin = src['origin']
    tip = u.git(repo, 'rev-parse', 'refs/heads/' + src['branch']).decode().strip()
    inspect(repo, data, tip)
    if remote:
        # Only a known HTTPS URL, without project Git configuration or helpers.
        refs = subprocess.check_output([u.GIT, 'ls-remote', '--symref', origin, 'HEAD',
                                        'refs/heads/*', 'refs/tags/v*'], cwd='/',
                                       env=dict(u.ENV, GIT_ALLOW_PROTOCOL='https'), timeout=30)
        print(refs.decode())
    else:
        print('local only, remote freshness unknown')


def main():
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest='cmd', required=True)
    lookup = actions.add_parser('check')
    lookup.add_argument('--remote', action='store_true')
    prep = actions.add_parser('prepare')
    prep.add_argument('--source', required=True, choices=u.REPOS)
    prep.add_argument('--ref', required=True)
    act = actions.add_parser('activate')
    act.add_argument('--lock', type=Path, default=CANDIDATE)
    act.add_argument('--approved-sha256', required=True)
    args = parser.parse_args()
    if args.cmd == 'check':
        for repo in u.REPOS:
            check(repo, args.remote)
        return
    with u.env.exclusive(Path(__file__)):
        if args.cmd == 'prepare':
            raw = encode(build(args.source, args.ref))
            with CANDIDATE.open('xb') as stream:
                stream.write(raw)
            print('candidate sha256:', u.digest(raw))
        else:
            u.require(args.lock.absolute() == CANDIDATE and not CANDIDATE.is_symlink(),
                      'expected upstream.candidate.lock')
            activate(CANDIDATE, args.approved_sha256)


def run():
    try:
        main()
    except (ValueError, TypeError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit('update: ' + str(error))


if __name__ == '__main__':
    run()
