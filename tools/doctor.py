"""Local diagnostics. Never starts a model, downloads objects or changes settings."""
from pathlib import Path
import platform
import json
import shutil
import subprocess
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
import environment as env
import upstream as u
import install


def check(hosts):
    print(platform.system(), 'Python', sys.version.split()[0], env.PYTHON, 'Git', env.GIT, env.TZ)
    print('CLI:', ', '.join(n for n in ('codex','qodercli','qoder') if shutil.which(n)) or '未发现，IDE 需单独确认')
    prefs = env.SETTINGS.get('complexity', {})
    for tool in ('lizard', 'ruff', 'pmd'):
        if tool in prefs:
            try:
                env.executable(tool, None, {'tools': prefs})
                print(tool, '可执行')
            except (ValueError, OSError):
                print(tool, '选配路径不可用，请运行 complexity.py configure 更新')
    ok = True
    try:
        data = u.load()
        for repo, src in data['sources'].items():
            print(repo, env.locate(repo), src['commit'][:12])
        u.verify(data)
        print('锁定对象和原文校验通过')
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as err:
        print('上游检查失败',err)
        ok = False
    selected = install.folders(hosts)
    local = env.ROOT/'.deliverykit/activation.json'
    try:
        state = json.loads(local.read_text()) if local.is_file() else {}
    except (ValueError, OSError):
        print('本机启用记录不可读')
        state = {}
        ok = False
    stamp = u.snapshot() if u.LOCK.is_file() else None
    for name in env.SKILLS:
        count = 0
        for folder in install.folders(env.HOSTS):
            status = install.status(name,folder)
            if status != 'missing':
                count += 1
            if folder in selected or status != 'missing':
                print(folder/name, status)
            if folder in selected:
                try:
                    install.validate(name,folder)
                    ok &= status == 'owned'
                    if status == 'owned' and state.get(str(folder/name),{}).get('snapshot') != stamp:
                        print('当前版本尚未在本机记录，执行 sync 后才能使用增量复盘')
                        ok = False
                except (ValueError, OSError) as error:
                    print(error)
                    ok = False
        if count > 1:
            print('提示：多个发现目录存在同名入口，请在宿主中核实来源。')
    return 0 if ok else 1


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--host', choices=env.HOSTS, action='append')
    args = p.parse_args()
    sys.exit(check(args.host or env.SETTINGS.get('hosts',['shared'])))
