"""Personal, read-only Python and Java quality checks."""

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from review_scope import commit, digest, git, require
from complexity_scope import collect, validate, select_paths, excluded
import complexity_decisions as decisions
import complexity_coverage as coverage
import complexity_tests as checks
from complexity_edit import compare_start, written_paths, require_enabled, MissingEditTools
from complexity_project import check_rules
from complexity_settings import apply_settings, auto_enabled, configure, preferences, project, TOOLS
from complexity_scan import PMD, RUFF, scan, isolated_directory, versions
from complexity_result import classify, finding, LIMITS, DIAGNOSTICS

MODE = {'edit': '编辑前后（已有改动）', 'snapshot': '存量', 'worktree': '工作区', 'target': '分支'}
LABELS = {
    'gap': '覆盖缺口',
    'alert': '提醒',
    'review': '待核实',
    'observe': '观察',
    'existing': '存量',
    'improved': '改善',
    'deleted': '删除',
    'normal': '常规',
}


def options(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    decision = argv[:1] == ['decision']
    p = scan_parser(decision)
    args = p.parse_args(argv[1:] if decision else argv)
    return validate_options(args, decision)


def scan_parser(decision):
    p = argparse.ArgumentParser(
        description='本地 Python / Java 质量自查',
        epilog='生成后开关 auto-status，工具安装 install，项目规范 project，本机设置 configure，记录管理 decision。各命令支持 --help。',
        allow_abbrev=False,
    )
    if decision:
        p.add_argument('action', choices=('set', 'list', 'revoke', 'resolve'))
        p.add_argument('identifier', nargs='?')
        p.add_argument('--state', choices=decisions.STATES)
        p.add_argument('--reason')
        p.add_argument('--until')
        p.add_argument('--write', action='store_true', help='明确授权写入个人记录')
    else:
        p.set_defaults(action=None)
    mode = p.add_mutually_exclusive_group(required=not decision)
    mode.add_argument('--snapshot', action='store_true', help='检查 HEAD 全量')
    mode.add_argument('--target', help='比较本地目标共同基线与 HEAD')
    mode.add_argument('--worktree', action='store_true', help='比较 HEAD 与实际工作区')
    p.add_argument('--path', action='append', default=[], help='仓库相对路径，可重复')
    for metric in LIMITS:
        p.add_argument('--max-' + metric.lower(), type=int)
    p.add_argument('--config', help='仓库外个人 JSON')
    p.add_argument('--ignore-decisions', action='store_true')
    p.add_argument('--no-personal', action='store_true', help='不读个人扫描偏好和处置')
    for tool in TOOLS:
        p.add_argument('--' + tool, help='仓库外可信可执行文件绝对路径')
    p.add_argument('--duplicates', action='store_true', help='仅存量，使用 PMD CPD')
    p.add_argument('--python-version', default='py311')
    p.add_argument('--java-version', default='17')
    if not decision:
        mode.add_argument('--settings', action='store_true', help='查看生效设置，不读取源码')
        p.add_argument('--probe', action='store_true', help='查看设置时执行已配置工具的版本命令')
        p.add_argument('--interactive', action='store_true', help='保留一次测量，逐行查询，exit 结束')
    p.add_argument('--after-edit', choices=['auto', 'once'], help='仅显式开启后检查写入文件，once 为兼容别名')
    from complexity_options import add_inputs
    add_inputs(p)
    p.add_argument('--confirm-coverage', action='store_true', help='已核实本轮报告与候选、源根及范围一致')
    p.add_argument('--no-coverage', action='store_true')
    p.add_argument('--no-test-checks', action='store_true')
    add_queries(p)
    return p


def validate_options(args, decision):
    require(not args.after_edit or (args.worktree and args.path), '--after-edit 需要 --worktree 和 --path')
    args.written = [str(Path(p)) for p in args.path]
    if decision:
        check_action(args)
    else:
        check_scan(args)
    require(not (args.no_personal and args.config is not None), '--no-personal 与 --config 冲突')
    args.ignore_decisions |= args.no_personal
    apply_settings(args)
    require(not args.duplicates or args.snapshot, '--duplicates 仅限 --snapshot')
    require(
        re.fullmatch('py3[0-9]{1,2}', args.python_version)
        and re.fullmatch('[0-9]{1,2}', args.java_version),
        '请使用 py311、17 等语言版本',
    )
    check_view(args)
    return args


def check_scan(args):
    require(not args.probe or args.settings, '--probe 需要 --settings')
    if args.settings or args.interactive:
        require(not (args.json or args.detail is not None or args.top is not None
                     or args.limit is not None or args.offset is not None), '请先请求摘要')
    if args.settings:
        require(not (args.interactive or args.rule or args.result or args.show_all or args.summary),
                '--settings 不接受查询参数')


def add_queries(p, interactive=False):
    p.add_argument('--show-all', action='store_true', help='列表包含静默项')
    p.add_argument('--rule', choices=[*LIMITS, *DIAGNOSTICS, 'CPD', 'GAP', 'COVERAGE', 'TEST_CHANGE'])
    p.add_argument('--result', help='续页或详情对应的结果标识')
    view = p.add_mutually_exclusive_group()
    if not interactive:
        view.add_argument('--json', action='store_true')
    else:
        p.set_defaults(json=False)
    view.add_argument('--summary', action='store_true')
    view.add_argument('--detail')
    view.add_argument('--top', type=int)
    p.add_argument('--offset', type=int)
    p.add_argument('--limit', type=int)


def check_action(args):
    scan = args.snapshot or args.worktree or args.target is not None
    require(not (args.ignore_decisions or args.no_personal or args.show_all or args.json
                 or args.summary or args.detail or args.top or args.offset or args.limit),
            '处置命令不能附加查询参数或跳过处置')
    if args.action != 'set':
        require(args.reason is args.state is args.until is None, '仅 set 支持状态、理由和截止时间')
    if args.action in ('list', 'revoke'):
        require(not scan and args.config is None and args.result is None and not args.duplicates,
                'list / revoke 不接受扫描范围或结果标识')
        require(git('rev-parse', '--show-prefix') == b'\n', '请在仓库根目录执行')
        args.path = select_paths(args.path, False)
    else:
        require(scan and args.result, '请带原扫描参数和 --result')
    if args.action == 'revoke':
        require(not args.path, '撤销只按记录 ID 操作，不接受 --path')
    if args.action == 'list':
        require(not args.identifier and not args.write, 'list 只读，无需 ID')
    else:
        require(args.identifier and args.write and not args.rule, '请指定 ID 并授权 --write')


def check_view(args):
    paging = args.offset is not None or args.limit is not None
    require(
        not paging or not (args.json or args.summary or args.detail is not None or args.top is not None),
        '分页参数与输出模式冲突',
    )
    require(
        not (args.rule or args.show_all) or not (args.json or args.detail is not None), '规则筛选不能与完整 JSON 或详情组合'
    )
    require(
        args.detail != ''
        and all(n is None or n > 0 for n in [args.top, args.limit])
        and (args.offset or 0) >= 0,
        '请核对 ID、偏移和条数',
    )
    require(not (args.detail or args.offset) or args.result, '续页或详情需要 --result')


def priority(row):
    kind, rule = row['kind'], row['rule']
    if kind == 'gap':
        return 0
    if kind in ('existing', 'improved', 'deleted', 'normal'):
        return 5
    if rule in DIAGNOSTICS or row.get('urgent'):
        return 1
    if row.get('hotspot') and row['missed_branch']:
        return 1
    if row.get('hotspot'):
        return 2
    if kind == 'review':
        return 3
    return 2 if rule == 'CC' else 4


def report(args, start=None):
    generated = args.after_edit
    if generated:
        require_enabled(args)
    meta = validate(args)
    check_rules(args.profiles, meta)
    written = written_paths(args, meta) if generated else ()
    checks.extend_scope(args, meta)
    pairs, gaps, candidate, empty = collect(meta, written)
    initial_gaps = gaps.copy()
    work = meta.copy()
    if start is not None:
        require(generated, '编辑起点仅限生成后检查')
        pairs = compare_start(meta, pairs, gaps, start)
        empty = '已有改动文件无本次变化'
        args = argparse.Namespace(**vars(args))
        args.ignore_decisions = True
    production, tests, configs = checks.split(args, meta, pairs)
    source_gaps = gaps.copy()
    extra_items = []
    if args.reports:
        # Classify before pairing moves, even when test diagnostics are disabled.
        sources = {p: pair for p, pair in production.items() if not excluded(p, args.test_exclusions)}
        meta['coverage'] = coverage.coverage(args, sources, source_gaps, extra_items, meta)
        meta['coverage_limits'] = args.coverage_limits
        meta['coverage_exclusions'] = args.test_exclusions
    test_groups, test_versions = [], {}
    if args.test_paths or args.test_configs:
        test_items, test_groups, test_versions, meta['test_checks'] = checks.inspect_changes(
            args, production, tests, configs, gaps)
        extra_items.extend(test_items)
    records, groups, versions = scan(args, production, gaps)
    versions.update(test_versions)
    groups.extend(test_groups)
    if args.reports:
        coverage.prioritize(extra_items, records, args.max_cc)
    if pairs:
        empty = None
    elif args.test_only and empty.startswith('没有适用'):
        empty = '所选测试或配置无适用变化'
    candidate_changed = False
    if args.worktree:
        check_rules(args.profiles, work)
        _, second, actual, _ = collect(work, written)
        if candidate != actual or second != initial_gaps or commit('HEAD') != meta['head']:
            gaps.add(('', '工作区读取期间变化，需重新扫描'))
            candidate_changed = True
        gaps.update(second)
    coverage.recheck(meta, extra_items, gaps, candidate_changed)
    return build_report(args, meta, production, gaps, candidate, empty, records, groups, versions,
                        extra_items, pairs, source_gaps)


def assign_basis(args, items):
    for row in items:
        rule = row['rule']
        if rule in LIMITS:
            value = row['after']
            if value and value > args.limits[rule]:
                row['basis'] = ('project' if value > args.project_limits.get(rule, value) else 'personal')
        elif rule in DIAGNOSTICS and not row.get('test'):
            tool = 'ruff' if row['path'].endswith('.py') else 'pmd'
            row['basis'] = 'project' if tool in args.profiles else 'personal'


def build_report(args, meta, pairs, gaps, candidate, empty, records, groups, versions, extra_items, inputs, coverage_gaps):
    functions, items = classify(args, pairs, records, gaps)
    gaps.update(coverage_gaps)
    items.extend(extra_items)
    for tokens, members in groups:
        items.append(
            finding('observe', 'CPD', *members[0], '核实同步修改风险', tokens=tokens, members=members)
        )
    items.extend(finding('gap', 'GAP', path, 0, error) for path, error in gaps)
    assign_basis(args, items)
    items.sort(
        key=lambda r: (
            priority(r),
            -r['after'] if args.snapshot and r['rule'] == 'CC' else 0,
            r['path'],
            r['line'],
            r.get('name', ''),
            r['rule'],
            digest(r),
        )
    )
    for i, row in enumerate(items, 1):
        row['id'] = 'Q%03d' % i
    limits = args.limits
    stats = statistics(pairs, functions, items, limits)
    data = dict(
        **meta,
        candidate=candidate,
        versions=versions,
        thresholds=limits,
        project_limits=args.project_limits,
        # Bind decisions to effective options, and the scan result to the exact import.
        profiles={k: digest(spec['options']) for k, spec in args.profiles.items()},
        profile_sources={k: digest(spec) for k, spec in args.profiles.items()},
        rules=[] if args.test_only else fixed_rules(args),
        ruff_selection=args.profiles.get('ruff', {}).get('options'),
        python_version=args.python_version,
        java_version=args.java_version,
        duplicates=args.duplicates,
        duplicate_groups=duplicate_count(args, groups, gaps),
        counts=dict(Counter(r['kind'] for r in items)),
        statistics=stats,
        functions=functions,
        items=items,
        empty=None if pairs or gaps else empty,
    )
    measurements = dict(records)
    if 'test_checks' in data:
        for path in data['test_checks']['tested']:
            if inputs[path][1] is not None:
                measurements.setdefault((path, 1), dict(functions=[], test_only=True))
    original = decisions.apply(args, data, inputs, measurements)
    data['result'] = digest([os.getcwd(), data])[:24]
    return data, original


def fixed_rules(args):
    # Project selectors and per-file ignores are resolved by Ruff itself.
    ruff = () if 'ruff' in args.profiles else RUFF
    return [*ruff, *args.profiles.get('pmd', {}).get('options', PMD)]


def duplicate_count(args, groups, gaps):
    if not args.duplicates or any(msg.startswith('pmd ') or ' cpd ' in msg for _, msg in gaps):
        return None
    return len(groups)


def statistics(pairs, functions, items, limits):
    stats = {}
    for ext, lang in [('.py', 'python'), ('.java', 'java')]:
        names = {n for n in pairs if n.endswith(ext)}
        if not names:
            continue
        current = [f['after'] for f in functions if f['path'] in names and f['after']]
        stats[lang] = dict(
            files=len(names),
            functions=len(current),
            measured_files=len({f['path'] for f in functions if f['path'] in names}),
            distribution=[
                sum(f['CC'] <= 10 for f in current),
                sum(10 < f['CC'] <= 20 for f in current),
                sum(f['CC'] > 20 for f in current),
            ],
            exceeded={k: sum(f[k] > limit for f in current) for k, limit in limits.items()},
            diagnostics=dict(
                Counter(
                    r['rule']
                    for r in items
                    if r['path'] in names and r['rule'] in DIAGNOSTICS and r['side'] == 'after'
                )
            ),
        )
    return stats


def short(text, size):
    text = ''.join(
        '\\u%04x' % ord(c) if unicodedata.category(c)[0] == 'C' or c in '\u2028\u2029' else c
        for c in str(text)
    )
    return text if len(text) <= size else text[: size - 1] + '…'


def describe(item, detail=False):
    value = ''
    if 'after' in item:
        value = '{}→{}'.format(*['–' if item[k] is None else item[k] for k in ('before', 'after')])
    if 'tokens' in item:
        value = str(item['tokens']) + ' tokens'
    loc = location(item, detail)
    if item.get('side') == 'before':
        loc = '旧版 '+loc
    name = short(item.get('name', ''), 300 if detail else 30)
    basis = {'project': '项目规则', 'personal': '个人建议'}.get(item.get('basis'))
    row = ' '.join(
        filter(None, [item['id'], LABELS[item['kind']], basis, item['rule'], value, loc, name, item['reason']])
    )
    if 'state' in item:
        row = decisions.STATES[item['state']] + ' ' + item['record'] + ' ' + row
    if detail:
        if 'members' in item:
            row += ' ' + ', '.join(f'{path}:{line}' for path, line in item['members'])
        if item['rule'] in DIAGNOSTICS:
            row += '，请核实触发条件和异常路径'
    return short(row, 1900 if detail else 200)


def location(item, detail):
    loc = short(item['path'], 700 if detail else 60)
    if not detail and loc.endswith('…'):
        loc = loc[:24] + '…' + short(item['path'][-35:], 35)
    if item['line']:
        loc += ':' + str(item['line'])
    if item.get('column'):
        loc += ':' + str(item['column'])
    return loc


def render(args, data):
    rid = data['result']
    require(args.result is None or args.result == rid, '结果已变化，请重新获取摘要')
    if args.json:
        return json.dumps(data, ensure_ascii=True, sort_keys=True)
    items = data['items']
    if args.detail:
        item = next((r for r in items if r['id'] == args.detail), None)
        require(item, '未知发现 ID，请刷新摘要')
        return describe(item, True)
    return listing(args, data)


def project_header(data):
    limits = data['thresholds']
    if any(limits[k] != LIMITS[k] for k in ('NLOC', 'PARAM')):
        yield 'NLOC ' + short(limits['NLOC'], 24) + ' PARAM ' + short(limits['PARAM'], 24)
    if data['exclude']:
        yield '排除 ' + short(','.join(data['exclude']), 70)
    standards = [k + '≤' + str(v) for k, v in data['project_limits'].items()]
    standards.extend(data['profiles'])
    if standards:
        yield '项目 ' + short(' '.join(standards), 100)


def header_lines(args, data):
    rid = data['result']
    counts = Counter(data['counts'])
    header = [
        MODE[data['mode']],
        short(','.join(data['paths']) or '全仓', 100),
        data['head'][:10],
        rid,
        f'CC 阈值 {short(args.max_cc, 32)}',
    ]
    header.extend(project_header(data))
    header.extend(coverage.headers(data, short))
    if data.get('coverage_exclusions'):
        header.append('覆盖率排除测试 ' + short(','.join(data['coverage_exclusions']), 70))
    if 'test_checks' in data:
        info = data['test_checks']
        header.append(f"测试 {info['files']} 文件 · 静态命中 {info['diagnostics']} · 变化提示 {info['changes']} · 移动 {len(info['moves'])}")
    if data['decisions'] == 'incomplete':
        header.append('个人处置匹配不完整，请修复个人记录或使用 --ignore-decisions')
    elif data['decisions'] == 'ignored':
        header.append('已跳过处置')
    if data['closable']:
        header.append(f"可关闭 {len(data['closable'])}，如 {data['closable'][0]}")
    attention = sum(r['kind'] in ('alert', 'observe', 'review', 'existing')
                    and r.get('state') not in decisions.QUIET for r in data['items'])
    header.append(f"静默 {data['quiet']} · 需关注 {attention}")
    header.extend(decisions.STATES[k] + ' ' + str(v) for k, v in data['dispositions'].items())
    if args.target:
        header.append('基线 ' + data['base'][:10])
    if data['empty']:
        header.append(data['empty'])
    for lang, stat in data['statistics'].items():
        header.append(f'{lang} {stat["files"]} 文件 {stat["functions"]} 函数')
        if args.snapshot:
            header.append('CC ≤10/11–20/>20 ' + '/'.join(map(str, stat['distribution'])))
            header.append('超限 ' + ' '.join(f'{k} {v}' for k, v in stat['exceeded'].items()))
            header.append(
                '含测量文件 '
                + str(stat['measured_files'])
                + ' · 诊断 '
                + str(sum(stat['diagnostics'].values()))
            )
    if args.snapshot:
        header.append(
            '重复组 ' + str(data['duplicate_groups'])
            if data['duplicate_groups'] is not None
            else '重复检测未完成'
            if args.duplicates
            else '重复检测未启用'
        )
    header.extend(
        LABELS[k] + ' ' + str(counts[k]) for k in LABELS if counts[k] or k in ('gap', 'review', 'alert')
    )
    if any(r['kind'] in ('review', 'deleted', 'improved') and not r.get('test')
           and r['rule'] != 'TEST_CHANGE' for r in data['items']) or any(
        r['rule'] == 'CC' and (r.get('after') or 0) > args.max_cc for r in data['items']
    ):
        header.append('请复核重构前后职责与行为')
    return header


def listing(args, data):
    rid = data['result']
    items = data['items']
    header = header_lines(args, data)
    rows = [r for r in items if r['rule'] == args.rule] if args.rule else items
    if not args.show_all:
        rows = [r for r in rows if r.get('state') not in decisions.QUIET]
    offset = args.offset or 0
    limit = args.top or args.limit or 5
    page = rows[offset : offset + limit]
    if args.limit is None and args.top is None:
        # Reserve room for the counters, continuation parameters and final newline.
        available = 2000 - len(' · '.join(header)) - 200
        page = page[: max(0, available // 201)]
    header.append(f'全局 {len(items)} · 匹配 {len(rows)} · 返回 {len(page)}')
    result = [' · '.join(header)] + [describe(r) for r in page]
    end = offset + len(page)
    if end < len(rows):
        rule = ' --rule ' + args.rule if args.rule else ''
        if args.show_all:
            rule += ' --show-all'
        result.append(f'剩余 {len(rows) - end} · --result {rid}{rule} --offset {end} --limit {limit}')
    return '\n'.join(result)


class QueryParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError('只接受筛选、分页和详情参数，请核对输入')


def interactive(args, data):
    parser = QueryParser(add_help=False, allow_abbrev=False)
    add_queries(parser, interactive=True)
    parser.set_defaults(result=data['result'], snapshot=args.snapshot, target=args.target,
                        max_cc=args.max_cc, duplicates=args.duplicates)
    for line in sys.stdin:
        if line.strip() in ('exit', 'quit'):
            break
        try:
            query = parser.parse_args(line.split())
            check_view(query)
            print(render(query, data), flush=True)
        except ValueError as error:
            print(short(error, 200), flush=True)


def settings(args):
    validate(args)
    print('自动检查', '开' if args.auto else '关', args.auto_source, '· 范围', short(','.join(args.path) or '全仓', 500))
    print('CC', short(args.max_cc, 32), args.cc_source, '· NLOC', args.limits['NLOC'], '· PARAM', args.limits['PARAM'],
          '·', args.python_version, args.java_version, '· 固定诊断', *fixed_rules(args))
    print('项目上限', args.project_limits or '未设置', '· 排除', short(','.join(args.exclude) or '无', 300))
    for tool, profile in args.profiles.items():
        print(tool, '按导入条件筛选', short(profile['path'], 200), profile['sha256'][:12],
              short(profile['options'], 220))
    print('覆盖率下限', args.minimums, '· 项目下限', args.coverage_limits)
    print('报告与源根', short(args.reports, 400), '· 测试', short(args.test_paths, 300),
          '· 配置', short(args.test_configs, 300))
    for spec in args.coverage_imports.values():
        print('覆盖率导入', short(spec['path'], 180), spec['sha256'][:12], '存量下限', spec['limits'],
              '范围', short(spec['include'], 160), '排除', short(spec['exclude'], 160), short(spec['notes'], 200))
    for warning in args.binding_conflicts:
        print('配置冲突', short(warning, 300))
    return tool_status(args)


def tool_status(args):
    configured = [name for name in TOOLS if getattr(args, name)]
    detected, gaps = {}, set()
    if args.probe and configured:
        with isolated_directory() as cwd:
            _, detected = versions(args, configured, cwd, gaps)
    for name in TOOLS:
        status = '未配置' if name not in configured else '不可用' if args.probe else '已配置，未探测'
        path = getattr(args, name)
        if args.probe and not path and not args.no_personal:
            path = tool_candidate(name)
            if path:
                status = 'PATH 候选，未执行，请核实后配置'
        print(name, detected.get(name, status), short(path or '', 300))
    return int(bool(gaps))


def tool_candidate(name):
    candidate = shutil.which(name)
    if not candidate:
        return None
    path = Path(candidate)
    if path.is_absolute() and Path.cwd() not in path.parents and Path.cwd() not in path.resolve().parents:
        return path
    return None


def main():
    argv = sys.argv[1:]
    if argv == ['auto-status']:
        print('on' if auto_enabled(*preferences()) else 'off')
        return 0
    if argv[:1] == ['install']:
        from complexity_install import install
        return install(argv[1:])
    if argv[:1] == ['project']:
        return project(argv[1:])
    if argv[:1] == ['configure']:
        return configure(argv[1:])
    args = options(argv)
    if args.action:
        return handle_decision(args)
    if args.settings:
        return settings(args)
    if args.after_edit and not args.auto:
        print(json.dumps({'skipped': 'disabled'}) if args.json else '自动检查关闭，未扫描')
        return 0
    try:
        data, _ = report(args)
    except MissingEditTools as error:
        print(json.dumps({'skipped': 'missing-tools'}) if args.json else str(error))
        return 1
    print(render(args, data), flush=True)
    if args.interactive:
        interactive(args, data)
    return int(bool(data['counts'].get('gap')) or data['decisions'] == 'incomplete')


def handle_decision(args):
    if args.action == 'list':
        for row in decisions.entries(args):
            print(short(row, 1000))
        return 0
    if args.action == 'revoke':
        decisions.change(args, decisions.read(decisions.storage()))
        return 0
    data, original = report(args)
    require(args.result == data['result'], '结果已变化，请重新获取摘要')
    require(data['decisions'] == 'checked', '请先修复个人处置记录')
    require(commit('HEAD') == data['head'] and (not args.target or commit(args.target) == data['target'])
            and decisions.scope(data, args) == data['scope'], '引用已变化，请重新扫描')
    decisions.change(args, original, data)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except subprocess.CalledProcessError:
        if sys.argv[1:2] == ['install']:
            sys.exit('工具安装失败，请检查下载源、Python venv 和 JDK')
        print('Git 范围不可用，请核对仓库、引用与共同基线')
        sys.exit(2)
    except (ValueError, OSError, RuntimeError) as error:
        print(short(error, 200))
        sys.exit(2)
