import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import sys
import unicodedata

from lib.validation import require
from lib.complexity.scope import validate
from lib.complexity import decisions
from lib.complexity import coverage
from lib.complexity.settings import TOOLS
from lib.complexity.scan import isolated_directory, versions
from lib.complexity.result import LIMITS, DIAGNOSTICS
from lib.complexity.arguments import add_queries, check_view
from lib.complexity.report import fixed_rules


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
