"""Opt-in coverage and test inspection. Bindings never enable generation hooks."""

from pathlib import Path

from lib.complexity.scope import select_paths, intersect, excluded
from lib.validation import require

MINIMUMS = dict(min_line=80, min_branch=70, min_diff_line=90, min_diff_branch=80)
REPORTS = {'jacoco': 'java_root', 'coverage_json': 'python_root'}
TESTS = ('test_path', 'test_config')
FIELDS = {*MINIMUMS, *REPORTS, *REPORTS.values(), *TESTS}


def add_minimums(parser):
    for key, default in MINIMUMS.items():
        parser.add_argument('--' + key.replace('_', '-'), type=int, help=f'覆盖率下限（默认 {default}%%）')


def add_inputs(parser):
    add_minimums(parser)
    parser.add_argument('--jacoco', help='已有 JaCoCo XML，与 --java-root 配对')
    parser.add_argument('--java-root', help='Java 报告源根')
    parser.add_argument('--coverage-json', help='已有 coverage.py JSON，与 --python-root 配对')
    parser.add_argument('--python-root', help='Python 报告源根')
    parser.add_argument('--test-path', action='append', help='测试源码路径，可重复')
    parser.add_argument('--test-config', action='append', help='检查指定配置文件的变更，可重复')


def percentage(value):
    require(type(value) is int and 0 <= value <= 100, '覆盖率下限须为 0 至 100 的整数')
    return value


def path(value, root=False):
    require(isinstance(value, str) and value != '-', '请提供仓库相对路径')
    require(select_paths([value], False) or root, '请指定具体文件或目录')
    return str(Path(value))


def validate(data):
    for key in MINIMUMS.keys() & data.keys():
        percentage(data[key])
    for key, root in REPORTS.items():
        require((key in data) == (root in data), key + ' 必须与 ' + root + ' 同时指定')
        if key in data:
            path(data[key])
            path(data[root], True)
    for key in TESTS:
        if key in data:
            require(isinstance(data[key], list) and data[key], '测试范围须为非空路径列表')
            for value in data[key]:
                path(value)


def update(args, data):
    for key, root in REPORTS.items():
        if getattr(args, key) is not None:
            data.get('coverage_imports', {}).pop(key, None)
        if getattr(args, key) == '-':
            require(getattr(args, root) is None, '清除报告时不能指定源根')
            data.pop(key, None)
            data.pop(root, None)
            setattr(args, key, None)
    changes = {k: getattr(args, k) for k in FIELDS if getattr(args, k) is not None}
    for key in TESTS:
        if changes.get(key) == ['-']:
            data.pop(key, None)
            changes.pop(key)
    validate(changes)
    if 'test_config' in changes:
        config_paths(changes['test_config'], True)
    data.update(changes)


def config_paths(values, worktree):
    configs = select_paths(values, worktree)
    require(all(not p.endswith(('.py', '.java')) and (not worktree or not Path(p).is_dir())
                for p in configs), '请指定配置文件，不能是目录或源码')
    return configs


def binding_conflicts(data, allowed, exclusions):
    """Validate each binding so a valid sibling cannot mask an unreachable one."""
    for key in TESTS:
        for value in data.get(key, []):
            name = path(value)
            candidates = [name]
            if allowed and not any(Path(name).is_relative_to(p) for p in allowed):
                # A test directory may contain allowed subpaths. A config must be an exact file.
                candidates = [p for p in allowed if key == 'test_path' and Path(p).is_relative_to(name)]
            if not any(not excluded(p, exclusions) for p in candidates):
                flag = '--' + key.replace('_', '-')
                yield f'{flag} {name} 不在允许范围内，请核对 --path 和 --exclude 或清除绑定'


def resolve(args, repo, once, prefs):
    args.minimums = {}
    args.default_minimums = set()
    for key, default in MINIMUMS.items():
        requested = getattr(args, key)
        if requested is None and key not in once and key not in repo and key not in prefs:
            args.default_minimums.add(key)
        value = requested if requested is not None else once.get(key, repo.get(key, prefs.get(key, default)))
        args.minimums[key] = max(percentage(value), repo.get(key, 0))
    args.coverage_limits = {k: repo[k] for k in MINIMUMS if k in repo}
    explicit = {k: getattr(args, k) for k in FIELDS - MINIMUMS.keys() if getattr(args, k) is not None}
    validate(explicit)
    require(not (args.no_coverage and (args.confirm_coverage or REPORTS.keys() & explicit.keys())),
            '--no-coverage 与报告参数冲突')
    require(not (args.no_test_checks and any(k in explicit for k in TESTS)), '--no-test-checks 与测试路径冲突')
    if args.after_edit:
        require(explicit.keys() <= {'test_config'}, '生成后只使用已绑定报告和测试目录')
        allowed = {path(v) for v in repo.get('test_config', [])}
        require(all(path(v) in allowed for v in explicit.get('test_config', [])), '生成后配置文件未绑定')
    bound = args.after_edit or (not args.path and not explicit)
    selected = repo if bound else explicit
    args.bound_reports = bool(bound)
    args.reports = {} if args.no_coverage else {
        k: (path(selected[k]), path(selected[root], True)) for k, root in REPORTS.items() if k in selected
    }
    args.coverage_imports = {k: v for k, v in repo.get('coverage_imports', {}).items()
                             if bound and k in args.reports}
    require(not args.reports or bound or args.path, '请用 --path 明确生产范围')
    require(not args.confirm_coverage or args.reports, '请指定要确认的报告')
    args.test_only = bool(explicit and not args.path and not args.reports)
    args.test_paths = [] if args.no_test_checks else list(map(path, selected.get('test_path', [])))
    config = explicit if args.after_edit else selected
    args.test_configs = [] if args.no_test_checks else list(map(path, config.get('test_config', [])))
    args.test_exclusions = list(map(path, selected.get('test_path', []))) if args.reports else []
    if args.snapshot:
        require(not args.test_only or args.test_paths, '配置变化需要增量比较')
        args.test_configs = []
    if args.test_only:
        require(not args.duplicates or args.test_paths, '请指定测试源码')
        args.path = args.test_paths + args.test_configs
        args.profiles = {}
        args.ruff_toml = None
    if getattr(args, 'settings', False):
        args.binding_conflicts = list(binding_conflicts(repo, args.restrictions, args.exclude))
        if args.binding_conflicts:
            # Settings only display stored paths. Never pass these to a scan.
            return
    for key in ('test_paths', 'test_configs'):
        # In edit mode test directories classify already restricted written files.
        # They never extend the read scope. Config files do, so validate those below.
        if args.after_edit and key == 'test_paths':
            continue
        values = getattr(args, key)
        if values:
            if args.restrictions:
                values = intersect(values, args.restrictions)
            require(not any(excluded(v, args.exclude) for v in values), '测试范围已被排除')
            setattr(args, key, sorted(set(values)))
    args.evidence = bool(args.reports or args.test_paths or args.test_configs)
