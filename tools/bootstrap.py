"""Prepare the locked objects and install explicit entry points."""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0,str(Path(__file__).resolve().parent))
import environment as env
import upstream as u
import install
import doctor


def fetch(path, repo, source):
    # Never fetch into a sibling or a configured user checkout.
    if path != env.ROOT/'.upstreams'/repo or path.is_symlink() or path.parent.is_symlink():
        raise ValueError('更新外部仓库须单独处理 ' + repo)
    url = env.origin(repo)
    if url != source['origin'] or source['branch'] != 'main':
        raise ValueError('unexpected source')
    def download(dest):
        subprocess.run([env.GIT, '-C', str(dest), '-c', 'core.hooksPath='+os.devnull,
                        '-c','http.followRedirects=false','fetch','--quiet','--no-recurse-submodules',
                        '--tags',url,'refs/heads/main:refs/heads/main'],check=True,
                       env=dict(env.ENV,GIT_ALLOW_PROTOCOL='https'),timeout=300)
        env.local_git(dest,'cat-file','-e',source['commit']+'^{commit}')
    if path.exists():
        if not env.matches(path,repo) or env.local_git(path,'rev-parse','--is-bare-repository').strip()!=b'true':
            raise ValueError('invalid managed repository')
        download(path)
    else:
        path.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
            dest = Path(tmp)/'objects.git'
            env.local_git(Path(tmp),'init','--bare','--template=',str(dest))
            env.local_git(dest,'remote','add','origin',url)
            download(dest)
            dest.rename(path)


def sync(offline=False, refresh=False):
    data = u.load()
    for repo, source in data['sources'].items():
        path = env.locate(repo)
        managed = path == env.ROOT/'.upstreams'/repo
        try:
            u.tree(repo,source['commit'])
        except subprocess.CalledProcessError:
            if offline or not managed:
                raise ValueError('缺少锁定对象，请检查路径或同步依赖：'+repo)
            fetch(path,repo,source)
        else:
            if refresh and managed:
                fetch(path,repo,source)
        print(repo, path, source['commit'][:12],flush=True)
    u.verify(data)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('command',nargs='?',default='bootstrap',
                   choices=['bootstrap','sync','install','uninstall','doctor','upgrade'])
    p.add_argument('--host',action='append',choices=env.HOSTS)
    p.add_argument('--offline',action='store_true')
    args = p.parse_args()
    hosts = args.host or env.SETTINGS.get('hosts',['shared'])
    if args.command == 'doctor':
        return doctor.check(hosts)
    if args.command == 'uninstall':
        install.manage('remove',hosts)
        return 0
    if args.command == 'install':
        u.verify(u.load())
        install.manage('install',hosts)
        return 0
    with env.exclusive(Path(__file__)):
        sync(args.offline, args.command=='upgrade' and not args.offline)
        if args.command == 'upgrade':
            import update_upstream
            for repo in env.ORIGINS:
                update_upstream.check(repo, not args.offline)
            print('仅检查。按来源选择版本后用 update_upstream.py prepare 生成候选。')
            return 0
        subprocess.run([env.PYTHON,'-I','-B',str(env.ROOT/'tests/check.py')],check=True)
        if args.command == 'sync':
            install.record()
            return 0
        install.manage('install',hosts)
        return doctor.check(hosts)


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:
        sys.exit(str(err))
