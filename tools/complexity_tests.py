"""Test diagnostics and narrowly scoped change signals, independent of coverage."""

from collections import defaultdict
from copy import copy
from pathlib import Path
import re

from complexity_result import comparison_context, compare_diagnostics, finding, mark_possible_moves
from complexity_scan import scan, TEST_PMD, TEST_RUFF
from complexity_scope import excluded, select_paths, tree
from review_scope import lines, ranges, require

REMOVED = re.compile(rb'@(?:Parameterized)?Test\b|\bdef\s+test_|\b(?:assert\w*|verify)\b')
SKIP = re.compile(rb'@(?:Ignore|Disabled)\b|\bpytest\.(?:mark\.)?skip(?:if)?\b')
OMIT = re.compile(rb'#\s*pragma:\s*no\s+(?:cover|branch)\b', re.I)
CONFIG = re.compile(rb'\b(?:includes?|excludes?|omit|exclude_lines|exclude_also|fail_under)\b')


def extend_scope(args, meta):
    if not args.evidence:
        return
    meta['production_paths'] = list(meta['paths']) if not args.test_only else []
    if args.test_configs:
        configs = select_paths(args.test_configs, args.worktree)
        for ref in (meta['head'], meta['base']):
            if ref:
                require(tree(ref, configs).keys() <= set(configs), '请指定具体配置文件')
        require(all(not p.endswith(('.py', '.java')) and (not args.worktree or not Path(p).is_dir())
                    for p in configs), '请指定配置文件，不能是目录或源码')
        meta['config_files'] = configs
    if meta['paths']:
        meta['paths'] = sorted(set(meta['paths'] + args.test_configs + ([] if args.after_edit else args.test_paths)))


def split(args, meta, pairs):
    if not args.evidence:
        return pairs, {}, {}
    configs = {p: pair for p, pair in pairs.items() if p in args.test_configs}
    sources = {p: pair for p, pair in pairs.items() if p not in configs}
    tests = {p: pair for p, pair in sources.items() if excluded(p, args.test_paths)}
    roots = meta['production_paths']
    production = {} if args.test_only else {p: v for p, v in sources.items() if not roots or excluded(p, roots)}
    return production, tests, configs


def moves(pairs):
    by_content = defaultdict(lambda: [[], []])
    for name, (a, b) in pairs.items():
        if (a is None) != (b is None):
            by_content[Path(name).suffix, b if a is None else a][int(a is None)].append(name)
    moved, ambiguous = {}, set()
    for old, new in by_content.values():
        if len(old) == len(new) == 1:
            moved[old[0]] = new[0]
        elif old and new:
            ambiguous.update(old + new)
    return moved, ambiguous


def diagnostics(args, tests, gaps):
    options = copy(args)
    options.test_rules = True
    options.profiles = {}
    options.ruff_toml = None
    records, groups, versions = scan(options, tests, gaps)
    items = []
    for ext in ('.py', '.java'):
        names = [n for n in tests if n.endswith(ext)]
        ctx = comparison_context(options, names, records)
        for name in names:
            sides = [records.get((name, i), {}) for i in (0, 1)]
            ctx.diagnostic_gap = any(r.get('failed') for r in sides) or any(p == name for p, _ in gaps)
            items.extend(compare_diagnostics(ctx, name, tests[name], sides))
    mark_possible_moves(items)
    for item in items:
        item.update(test=True, basis='personal')
    return items, groups, versions


def signals(name, pair, role):
    if role == 'test' and pair[1] is None:
        yield finding('review', 'TEST_CHANGE', name, 1, '测试文件删除或移出范围', side='before', urgent=True)
        return
    left, right = [lines(data or b'') for data in pair]
    for a, b, c, d in ranges('net', None, None, left, right):
        old, new = b''.join(left[a:b]), b''.join(right[c:d])
        reasons = []
        if role == 'config' and (CONFIG.search(old) or CONFIG.search(new)):
            reasons.append('覆盖率或排除配置相关行变化')
        if role == 'test' and SKIP.search(new):
            reasons.append('新增跳过标记相关行')
        if role == 'production' and OMIT.search(new):
            reasons.append('新增覆盖率排除标记相关行')
        urgent = bool(reasons)
        if role == 'test' and REMOVED.search(old):
            reasons.append('移除测试声明或断言相关行，请核实替换内容')
        if reasons:
            yield finding('review', 'TEST_CHANGE', name, c + 1 if new else a + 1,
                          '，'.join(reasons), side='after' if new else 'before',
                          urgent=urgent, old_range=[a, b], new_range=[c, d])


def inspect_changes(args, production, tests, configs, gaps):
    items, groups, versions = diagnostics(args, tests, gaps)
    details = dict(paths=args.test_paths, configs=args.test_configs, files=len(tests), tested=sorted(tests),
                   rules=list(TEST_RUFF) + list(TEST_PMD) if args.test_paths else [],
                   diagnostics=sum(item['side'] == 'after' for item in items), changes=0, moves={})
    if args.snapshot:
        return items, groups, versions, details
    checks = [('test', tests), ('config', configs)]
    if args.test_paths or args.test_configs:
        checks.append(('production', {p: v for p, v in production.items()
                                      if p.endswith('.py') and p not in tests}))
    for role, pairs in checks:
        moved, ambiguous = moves(pairs)
        if role == 'test':
            details['moves'] = moved
        skip = moved.keys() | set(moved.values()) if role != 'config' else set()
        for name, pair in pairs.items():
            if name in skip:
                continue
            if role == 'config':
                try:
                    for content in pair:
                        (content or b'').decode('utf8')
                except UnicodeError:
                    gaps.add((name, '配置文件不是 UTF-8'))
                    continue
            for item in signals(name, pair, role):
                if name in ambiguous:
                    item['reason'] += '，移动归属待核实'
                details['changes'] += 1
                # Preserve an independent signal if a static finding is later silenced.
                items.append(item)
    return items, groups, versions, details
