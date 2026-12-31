"""Read-only comparison against the locked upstream versions."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import upstream as u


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


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['check'])
    parser.add_argument('--remote', action='store_true')
    args = parser.parse_args()
    try:
        for repo in u.REPOS:
            check(repo, args.remote)
    except (ValueError, KeyError, OSError, subprocess.SubprocessError) as error:
        sys.exit('update: ' + str(error))
