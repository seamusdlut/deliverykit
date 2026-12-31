"""Explicit machine setup and one-shot, repository-bound restrictions."""

import argparse
import json
import os
from pathlib import Path
import tempfile

import environment as env
from review_scope import require, unique

TOOLS = ('lizard', 'ruff', 'pmd')


def save_json(path, data):
    with tempfile.NamedTemporaryFile(dir=str(path.parent), delete=False, mode='w') as output:
        tmp = Path(output.name)
        try:
            json.dump(data, output, ensure_ascii=True, indent=2)
            output.write('\n')
            output.close()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def threshold(value):
    require(type(value) is int and value > 0, 'maxCC / --max-cc 请使用正整数')
    return value


def configure(argv):
    parser = argparse.ArgumentParser(description='更新 KIT 本机扫描设置', allow_abbrev=False)
    for tool in TOOLS:
        parser.add_argument('--' + tool, help='可信绝对路径，传 - 清除')
    parser.add_argument('--auto', choices=['on', 'off'])
    parser.add_argument('--max-cc', type=int)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args(argv)
    require(args.write, '请明确授权 --write 更新 KIT 本机设置')
    require(not env.CONFIG.is_symlink(), '本机配置不能是链接')
    with env.exclusive(Path(__file__)):
        settings = env.config()
        prefs = settings.setdefault('complexity', {})
        for tool in TOOLS:
            value = getattr(args, tool)
            if value == '-':
                prefs.pop(tool, None)
            elif value is not None:
                prefs[tool] = env.executable(tool, None, {'tools': {tool: value}})
                require(Path.cwd() not in Path(value).resolve().parents, '请使用当前仓库外的工具')
        if args.auto:
            prefs['auto'] = args.auto == 'on'
        if args.max_cc is not None:
            prefs['maxCC'] = threshold(args.max_cc)
        save_json(env.CONFIG, settings)
    print('已更新本机设置。自动检查偏好', '开' if prefs.get('auto') else '关')


def restrictions(filename):
    path = Path(filename).resolve(strict=True)
    require(path.is_file() and Path.cwd() not in path.parents, '--config 请指定仓库外 JSON')
    data = json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique)
    require(isinstance(data, dict), '--config 需要 JSON 对象')
    unknown = data.keys() - {'root', 'maxCC', 'paths'}
    require(not unknown, '请删除未知字段 ' + ', '.join(sorted(unknown)))
    require(data.get('root') == str(Path.cwd()), 'root 必须为当前仓库规范绝对路径')
    if 'maxCC' in data:
        threshold(data['maxCC'])
    if 'paths' in data:
        paths = data['paths']
        require(isinstance(paths, list) and paths and all(isinstance(p, str) and p for p in paths),
                'paths 请使用非空相对路径列表')
    return data


def apply_settings(args):
    prefs = {} if args.no_personal else env.config().get('complexity', {})
    args.auto = prefs.get('auto', False)
    repo = restrictions(args.config) if args.config is not None else {}
    args.restrictions = repo.get('paths', [])
    args.cc_source = ('本次' if args.max_cc is not None else '仓库配置' if 'maxCC' in repo
                      else '本机' if 'maxCC' in prefs else '内置')
    if args.max_cc is None:
        args.max_cc = repo.get('maxCC', prefs.get('maxCC', 10))
    threshold(args.max_cc)
    for tool in TOOLS:
        if getattr(args, tool) is None:
            setattr(args, tool, prefs.get(tool))
