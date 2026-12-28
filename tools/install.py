"""Install or remove owned links only. Preserve the original single-skill CLI."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import environment as env
from upstream import snapshot

ROOT = env.ROOT
PSTACK = ('automate-me', 'unslop')


def source(name):
    return ROOT/('adapters' if name in PSTACK else 'skills')/name


def folders(hosts, home=None):
    home = home or Path.home()
    return list(dict.fromkeys(home/env.HOSTS[h] for h in hosts))


def status(name, folder):
    src = source(name)
    dst = folder/name
    if dst.is_symlink():
        return 'owned' if dst.readlink() == src else 'foreign'
    return 'foreign' if dst.exists() else 'missing'


def validate(name, folder):
    src = source(name)
    if not (src/'SKILL.md').is_file():
        raise ValueError('缺少 SKILL.md')
    for script in (src/'kit.py', ROOT/'tools/paths.py'):
        if not script.is_file():
            raise ValueError('缺少路径脚本 ' + str(script))
    if folder.parent.name == '.agents' and not (src/'agents/openai.yaml').is_file():
        raise ValueError('缺少 Codex 调用策略')
    if 'disable-model-invocation: true' not in (src/'SKILL.md').read_text().split('---')[1]:
        raise ValueError('缺少手动调用声明')


def link(action, name, folder):
    src = source(name)
    dst = folder/name
    state = status(name, folder)
    if state == 'foreign':
        raise ValueError('已有其他安装，未改动 ' + str(dst))
    if action == 'remove':
        if state == 'owned':
            dst.unlink()
            return '已移除自有链接'
        return '未安装'
    validate(name, folder)
    if state == 'owned':
        return '已安装'
    folder.mkdir(parents=True, exist_ok=True)
    dst.symlink_to(src, target_is_directory=True)
    return '已建立链接'


def record(home=None):
    home = home or Path.home()
    state = ROOT/'.deliverykit'
    if state.is_symlink():
        raise ValueError('invalid state directory')
    state.mkdir(exist_ok=True, mode=0o700)
    path = state/'activation.json'
    if path.is_symlink():
        raise ValueError('invalid activation file')
    old = json.loads(path.read_text()) if path.exists() else {}
    current = snapshot()
    records = {}
    for folder in folders(env.HOSTS, home):
        for skill in env.SKILLS:
            if status(skill,folder) == 'owned':
                key = str(folder/skill)
                prior = old.get(key,{})
                records[key] = prior if prior.get('snapshot') == current else {
                    'snapshot': current, 'since': datetime.now(timezone.utc).isoformat()}
    with tempfile.NamedTemporaryFile(mode='w', dir=state, delete=False) as f:
        json.dump(records, f, indent=2)
    os.replace(f.name, path)


def manage(action, hosts, skills=env.SKILLS, home=None):
    targets = [(folder, name) for folder in folders(hosts,home) for name in skills]
    for folder, name in targets:
        if status(name, folder) == 'foreign':
            raise ValueError('同名冲突，未改动 ' + str(folder/name))
        if action == 'install':
            validate(name,folder)
    if action == 'remove' and any(f.parent.name == '.agents' for f,_ in targets):
        print('注意：共享目录移除会影响所有读取该目录的工具。')
    created = []
    try:
        for folder, name in targets:
            new = action == 'install' and status(name,folder) == 'missing'
            message = link(action,name,folder)
            if new:
                created.append((folder,name))
            if action == 'install' and (folder/name).resolve(strict=True) != source(name):
                raise ValueError('安装校验失败')
            print(folder/name, message)
        # Only retire a broken link created by an older installation of this checkout.
        for folder, name in targets:
            legacy = folder/'automate-me'
            if (name == 'automate-delivery' and legacy.is_symlink() and not legacy.exists()
                    and legacy.readlink() == ROOT/'skills'/'automate-me'):
                legacy.unlink()
        if any(name in env.SKILLS for _,name in targets):
            record(home)
    except Exception:
        for folder, name in reversed(created):
            if status(name, folder) == 'owned':
                link('remove',name,folder)
        raise


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('action', choices=['install','remove','uninstall','doctor'])
    p.add_argument('skill', nargs='?', choices=(*env.SKILLS, 'pstack'))
    p.add_argument('--host', action='append', choices=env.HOSTS)
    args = p.parse_args()
    hosts = args.host or env.SETTINGS.get('hosts',['shared'])
    try:
        if args.action == 'doctor':
            import doctor
            if args.skill == 'pstack':
                import upstream
                upstream.verify(upstream.load())
                states = []
                for folder in folders(hosts):
                    for name in PSTACK:
                        validate(name,folder)
                        states.append(status(name,folder))
                        print(folder/name, states[-1])
                sys.exit(0 if all(s == 'owned' for s in states) else 1)
            sys.exit(doctor.check(hosts))
        if args.skill == 'pstack' and args.action == 'install':
            import upstream
            upstream.verify(upstream.load())
        manage('install' if args.action == 'install' else 'remove', hosts,
               PSTACK if args.skill == 'pstack' else [args.skill] if args.skill else env.SKILLS)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
