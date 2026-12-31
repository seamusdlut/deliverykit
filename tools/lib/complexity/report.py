import argparse
from collections import Counter
import os

from lib.validation import digest, require
from lib.git_ops import commit
from lib.complexity.scope import collect, validate, excluded
from lib.complexity import decisions
from lib.complexity import coverage
from lib.complexity import tests as checks
from lib.complexity.edit import compare_start, written_paths, require_enabled
from lib.complexity.project import check_rules
from lib.complexity.scan import PMD, RUFF, scan
from lib.complexity.result import classify, finding, LIMITS, DIAGNOSTICS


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
