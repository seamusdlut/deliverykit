"""Machine preferences, opt-in project settings and one-shot restrictions."""

import argparse
import json
import os
from pathlib import Path
import tempfile

import environment as env
from lib.complexity import options as extra
from lib.validation import digest, require, unique
from lib.git_ops import git
from lib.complexity.project import METRICS, import_rules, load, ruff_toml, validate_profile
from lib.complexity.result import LIMITS
from lib.complexity.scope import intersect, select_paths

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
    require(type(value) is int and value > 0, '指标阈值请使用正整数')
    return value


def configure(argv):
    parser = argparse.ArgumentParser(description='更新 KIT 本机扫描设置', allow_abbrev=False)
    for tool in TOOLS:
        parser.add_argument('--' + tool, help='可信绝对路径，传 - 清除')
    parser.add_argument('--auto', choices=['on', 'off'])
    extra.add_minimums(parser)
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
        for key in extra.MINIMUMS:
            if getattr(args, key) is not None:
                prefs[key] = extra.percentage(getattr(args, key))
        save_json(env.CONFIG, settings)
    print('已更新本机设置。自动检查默认值', '开' if prefs.get('auto') else '关')


def restrictions(filename):
    path = Path(filename).resolve(strict=True)
    require(path.is_file() and Path.cwd() not in path.parents, '--config 请指定仓库外 JSON')
    data = json.loads(path.read_text(encoding='utf8'), object_pairs_hook=unique)
    require(isinstance(data, dict) and 'profiles' not in data, '请通过 project 导入工具规则')
    require('coverage_imports' not in data, '单次文件不接受导入配置')
    require('auto' not in data, '--config 不接受自动检查开关')
    require(not (data.keys() & (extra.FIELDS - extra.MINIMUMS.keys())), '单次文件不接受报告或测试绑定')
    return validate_profile(data)


def apply_limits(args, repo, once, prefs):
    args.project_limits = {k: repo[key] for k, key in METRICS.items() if key in repo}
    args.limits = {}
    for metric, key in METRICS.items():
        standard = repo.get(key)
        requested = getattr(args, 'max_' + metric.lower())
        choices = [(requested, '本次'), (once.get(key), '单次配置'), (prefs.get(key), '本机'),
                   (standard, '项目'), (LIMITS[metric], '内置')]
        limit, source = next((v, label) for v, label in choices if v is not None)
        if standard and standard <= threshold(limit):
            limit, source = standard, '项目'
        args.limits[metric] = threshold(limit)
        if metric == 'CC':
            args.cc_source = source
    args.max_cc = args.limits['CC']


def preferences(skip=False):
    if skip:
        return {}, {}
    return env.config().get('complexity', {}), load(project_file())


def auto_enabled(prefs, repo):
    return repo.get('auto', prefs.get('auto', False)) is True


def verify_edit_settings(args):
    # A host may reuse parsed arguments across edits. Check before collecting any candidate.
    require(args.after_edit and args.auto, '未启用生成后检查')
    require(args.edit_root == Path.cwd(), '仓库已切换，请重新确认写入范围和参数')
    prefs, repo = preferences()
    require(auto_enabled(prefs, repo), '未启用生成后检查')
    once = restrictions(args.config) if args.config is not None else {}
    require(args.edit_settings == digest([prefs, repo, once]), '扫描设置已变化，请重新确认写入范围和参数')


def apply_settings(args):
    prefs, repo = preferences(args.no_personal or args.action in ('list', 'revoke'))
    args.auto = auto_enabled(prefs, repo)
    args.auto_source = '项目' if 'auto' in repo else '本机' if 'auto' in prefs else '默认'
    if args.after_edit and not args.auto:
        return
    once = restrictions(args.config) if args.config is not None else {}
    if args.after_edit:
        args.edit_root = Path.cwd()
        args.edit_settings = digest([prefs, repo, once])
    args.profiles = repo.get('profiles', {})
    args.ruff_toml = ruff_toml(args.profiles['ruff']['options']) if 'ruff' in args.profiles else None
    args.restrictions = select_paths(repo.get('paths', []), False)
    if 'paths' in once:
        args.restrictions = intersect(args.restrictions, select_paths(once['paths'], False))
    args.exclude = select_paths(repo.get('exclude', []) + once.get('exclude', []), False)
    apply_limits(args, repo, once, prefs)
    extra.resolve(args, repo, once, prefs)
    for tool in TOOLS:
        if getattr(args, tool) is None:
            setattr(args, tool, prefs.get(tool))


def private_folder(name):
    home = Path.home().resolve(strict=True)
    folder = home / '.deliverykit' / name
    require(not folder.is_relative_to(Path.cwd()) and not folder.parent.is_symlink()
            and not folder.is_symlink(), '请使用仓库外无链接的个人目录')
    return folder


def project_file():
    path = private_folder('projects') / (digest(str(Path.cwd())) + '.json')
    require(not path.is_symlink(), '项目配置不可为链接')
    return path


def project(argv):
    parser = argparse.ArgumentParser(description='更新当前仓库个人配置，规则文件传 - 取消导入', allow_abbrev=False)
    extra.add_inputs(parser)
    for rule in METRICS:
        parser.add_argument('--max-' + rule.lower(), dest=METRICS[rule], type=int)
    parser.add_argument('--path', dest='paths', action='append')
    parser.add_argument('--exclude', action='append')
    parser.add_argument('--auto', choices=['on', 'off', 'inherit'], help='本项目启用、关闭或沿用本机偏好')
    parser.add_argument('--import-coverage', nargs='?', const='', metavar='FILE', help='预览覆盖率配置，确认后加 --write')
    parser.add_argument('--ruff-config')
    parser.add_argument('--pmd-config')
    parser.add_argument('--reset', action='store_true', help='先恢复本项目默认设置')
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args(argv)
    require(git('rev-parse', '--show-prefix') == b'\n', '请在仓库根目录执行')
    path = project_file()
    if args.import_coverage is not None:
        from lib.complexity.imports import import_settings
        require(not any(v is not None and v is not False for k, v in vars(args).items()
                        if k not in ('import_coverage', 'write')), '请单独导入覆盖率配置')
        def prepare():
            data = load(path)
            import_settings(args.import_coverage, data, env.config().get('complexity', {}))
            return validate_profile(data)
        if not args.write:
            prepare()
            print('仅预览，核对后追加 --write 保存到个人设置')
            return
        with env.exclusive(Path(__file__)):
            data = prepare()
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            save_json(path, data)
        print('已保存覆盖率绑定，自动开关保持不变')
        return
    if not args.write:
        require(not any(v is not None and v is not False for v in vars(args).values()), '请使用 --write 确认更新项目设置')
        print(path)
        return
    with env.exclusive(Path(__file__)):
        data = {'root': str(Path.cwd())} if args.reset else load(path)
        for key in (*METRICS.values(), 'paths', 'exclude'):
            if getattr(args, key) is not None:
                data[key] = getattr(args, key)
        if args.auto == 'inherit':
            data.pop('auto', None)
        elif args.auto:
            data['auto'] = args.auto == 'on'
        profiles = data.setdefault('profiles', {})
        for tool in ('ruff', 'pmd'):
            name = getattr(args, tool + '_config')
            if name == '-':
                profiles.pop(tool, None)
            elif name:
                profiles[tool] = import_rules(tool, name)
        extra.update(args, data)
        validate_profile(data)
        if args.paths or args.exclude or args.test_path or args.test_config:
            conflicts = list(extra.binding_conflicts(data, data.get('paths', []), data.get('exclude', [])))
            require(not conflicts, '配置冲突 ' + '、'.join(conflicts))
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        save_json(path, data)
    print('已更新本项目个人配置', path)
