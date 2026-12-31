"""Machine-only settings and Git discovery. No implicit network operations."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / '.deliverykit.local.json'
HOSTS = {'shared': '.agents/skills', 'codex': '.agents/skills', 'qoder': '.qoder/skills'}
SKILLS = ('delivery-mode', 'automate-delivery')
ORIGINS = {'pstack': 'backnotprop/pstack', 'superpowers': 'obra/superpowers',
           'mattpocock-skills': 'mattpocock/skills'}
ENV = dict(PATH=os.defpath, LC_ALL='C', GIT_CONFIG_NOSYSTEM='1',
           GIT_CONFIG_GLOBAL=os.devnull, GIT_NO_LAZY_FETCH='1',
           GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='', GIT_OPTIONAL_LOCKS='0')


def config(path=CONFIG):
    data = json.loads(path.read_text(encoding='utf8')) if path.exists() else {}
    if not isinstance(data, dict) or set(data) - {'hosts','upstreams','timezone','tools','complexity'}:
        raise ValueError('invalid machine settings')
    hosts = data.get('hosts', ['shared'])
    paths = data.get('upstreams', {})
    tools = data.get('tools', {})
    if (not isinstance(hosts, list) or not hosts or not all(isinstance(h,str) and h in HOSTS for h in hosts)
            or not isinstance(paths, dict) or set(paths) - set(ORIGINS)
            or not isinstance(tools, dict) or set(tools) - {'git','python'}
            or not all(isinstance(x, str) and x for x in [*paths.values(), *tools.values()])):
        raise ValueError('invalid host, repository or tool')
    prefs = data.get('complexity', {})
    minimums = {'min_line', 'min_branch', 'min_diff_line', 'min_diff_branch'}
    if not isinstance(prefs, dict) or prefs.keys() - {'auto','maxCC','lizard','ruff','pmd', *minimums}:
        raise ValueError('未知 complexity 配置')
    for key in minimums & prefs.keys():
        if type(prefs[key]) is not int or not 0 <= prefs[key] <= 100:
            raise ValueError('complexity.' + key + ' 需要 0 至 100 的整数')
    if type(prefs.get('auto', False)) is not bool:
        raise ValueError('complexity.auto 需要布尔值')
    if type(prefs.get('maxCC', 10)) is not int or prefs.get('maxCC', 10) <= 0:
        raise ValueError('complexity.maxCC 需要正整数')
    for name in ('lizard','ruff','pmd'):
        if name in prefs and not isinstance(prefs[name], str):
            raise ValueError('complexity.' + name + ' 需要路径字符串')
    return data


def executable(name, default, settings):
    value = settings.get('tools', {}).get(name, 'auto')
    if value == 'auto':
        value = default
    if not value or not Path(value).is_absolute() or not Path(value).is_file() or not os.access(value, os.X_OK):
        raise ValueError('need an absolute executable: ' + name)
    return value


try:
    SETTINGS = config()
    GIT = executable('git', shutil.which('git', path=os.defpath), SETTINGS)
    PYTHON = executable('python', sys.executable, SETTINGS)
    TZ = ZoneInfo(SETTINGS.get('timezone','Asia/Shanghai'))
except (ValueError, TypeError, OSError, ZoneInfoNotFoundError) as error:
    sys.exit('检查 .deliverykit.local.json、系统 Git 和时区库：' + str(error))


def origin(repo):
    return 'https://github.com/' + ORIGINS[repo] + '.git'


def local_git(path, *args):
    return subprocess.check_output([GIT, '--no-replace-objects', '-C', str(path), *args],
                                   env=ENV, stderr=subprocess.PIPE)


def matches(path, repo):
    if not path.is_dir() or not ((path/'.git').exists() or (path/'HEAD').is_file()):
        return False
    try:
        url = local_git(path,'config','--local','--get-all','remote.origin.url').decode().strip()
        return url.removesuffix('.git') in ('https://github.com/'+ORIGINS[repo],
                                            'git@github.com:'+ORIGINS[repo])
    except subprocess.CalledProcessError:
        return False


def locate(repo, root=ROOT, settings=SETTINGS):
    override = settings.get('upstreams', {}).get(repo)
    if override:
        path = (root / Path(override).expanduser()).resolve()
        if not matches(path, repo):
            raise ValueError('configured source unavailable or mismatched: ' + repo)
        return path
    sibling = root.parent / repo
    if not sibling.is_symlink() and matches(sibling, repo):
        return sibling
    managed = root / '.upstreams' / repo
    if managed.parent.is_symlink() or managed.is_symlink():
        raise ValueError('unexpected managed link: ' + repo)
    if managed.exists() and not matches(managed, repo):
        raise ValueError('managed source mismatch: ' + repo)
    return managed


@contextmanager
def exclusive(path):
    import fcntl
    with path.open('rb') as mutex:
        fcntl.flock(mutex, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
