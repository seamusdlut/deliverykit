"""Compare observations without inferring ownership from line numbers."""

import ast
import hashlib
from collections import defaultdict
from dataclasses import dataclass
import re

from lib.validation import digest
from lib.diff import lines, ranges
from lib.complexity.scan import PMD, RUFF, TEST_PMD, TEST_RUFF

LIMITS = {'CC': 10, 'NLOC': 50, 'PARAM': 5}
DIAGNOSTICS = {**RUFF, **PMD, **TEST_RUFF, **TEST_PMD}


def python_symbols(tree):
    """Walk lexical owners without treating equal method names as equal definitions."""
    stack = [(tree, ())]
    while stack:
        node, owners = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node, owners
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            owners = (*owners, node.name)
        stack.extend((child, owners) for child in ast.iter_child_nodes(node))


def coverage(path, content, functions, gaps):
    # Independent coverage hints only. Never synthesize a missing measurement.
    if path.endswith('.py'):
        try:
            parsed = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError, UnicodeError):
            gaps.add((path, '本机 Python 无法核实函数范围，请核对解释器版本'))
            return
        starts = {f['line']: f for f in functions}
        for node, owners in python_symbols(parsed):
            if node.lineno not in starts:
                gaps.add((path, 'Python 函数未测量'))
                continue
            f = starts[node.lineno]
            f['signature'] = digest([owners, f['signature']])
            f['name'] = '.'.join((*owners, node.name))
            if node.decorator_list:
                f['decorator_line'] = node.decorator_list[0].lineno
    else:
        for record in re.findall(rb'\brecord\s+([\w$]+)\s*(?:<[^{}]*>)?\s*\(', content):
            if re.search(rb'\b' + re.escape(record) + rb'\s*\{', content):
                gaps.add((path, 'record 紧凑构造器可能漏测'))
        if not functions and re.search(rb'\)\s*(?:throws [^{;]+)?\s*\{', content):
            gaps.add((path, '疑似 Java 方法未测量'))


def finding(kind, rule, path, line, reason, **extra):
    return dict(kind=kind, rule=rule, path=path, line=line, reason=reason, **extra)


def group_functions(data):
    groups = defaultdict(list)
    for f in data.get('functions', []):
        groups[f['signature']].append(f)
    return groups


def changed(pair):
    before, after = [lines(data or b'') for data in pair]
    blocks = list(ranges('net', None, None, before, after))
    return [[(block[i], block[i + 1]) for block in blocks if block[i] < block[i + 1]] for i in (0, 2)]


def intersects(f, intervals):
    return any(a < f['end'] and b >= f.get('decorator_line', f['line']) for a, b in intervals)


@dataclass
class Context:
    snapshot: bool
    restricted: bool
    lost: bool
    gained: bool
    max_cc: int
    uncertain: bool = False
    diagnostic_gap: bool = False
    added_names: frozenset = frozenset()

    def status(self, before, after, ambiguous):
        if self.snapshot:
            return 'snapshot'
        if self.uncertain or ambiguous:
            return 'review'
        if not before:
            return 'review' if self.lost or (self.restricted and after['CC'] > self.max_cc) else 'added'
        if not after:
            return 'review' if self.gained or self.restricted else 'deleted'
        return 'matched'

    def diagnostic(self, old, new):
        if self.snapshot:
            return 'observe'
        if self.diagnostic_gap or max(len(old), len(new)) > 1:
            return 'review'
        if not new:
            return 'deleted'
        if old:
            return 'existing'
        return 'alert'


def matches(old, new):
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key, []), new.get(key, [])
        if len(a) > 1 or len(b) > 1:
            for f in a:
                yield f, None, True
            for f in b:
                yield None, f, True
        else:
            yield next(iter(a), None), next(iter(b), None), False


def shares_block(f, regions, extras):
    return any(
        intersects(f, [region]) and any(intersects(x, [region]) for x in extras) for region in regions
    )


def calls_new_helper(function, source, added):
    # Heuristic only: a reference warrants review, never an automatic mapping.
    if not added:
        return False
    body = b''.join(lines(source)[function['line'] - 1 : function['end']])
    return any(name in added for name in re.findall(rb'([\w$]+)\s*\(', body))


def compare_functions(ctx, path, pair, sides):
    blocks = changed(pair)
    old, new = [group_functions(side) for side in sides]
    extras = [
        [f for k in side.keys() - other.keys() for f in side[k]] for side, other in [(old, new), (new, old)]
    ]
    for a, b, ambiguous in matches(old, new):
        if ambiguous and not ctx.snapshot and not any(
            f and intersects(f, r) for f, r in zip((a, b), blocks)
        ):
            continue
        if a and b and not any(intersects(f, r) for f, r in zip((a, b), blocks)):
            continue
        status = ctx.status(a, b, ambiguous)
        if (
            status == 'matched'
            and a['CC'] > b['CC']
            and (any(shares_block(*vals) for vals in zip((a, b), blocks, extras))
                 or calls_new_helper(b, pair[1], ctx.added_names))
        ):
            status = 'review'
        delta = {k: b[k] - a[k] if status == 'matched' else None for k in LIMITS}
        yield dict(path=path, before=a, after=b, delta=delta, status=status, ambiguous=ambiguous)


def cc_result(status, after, delta, max_cc):
    if status == 'review':
        return 'review', '来源或对应关系未定，请核实移动、拆合及行为'
    if status == 'deleted':
        return 'deleted', '函数消失，不推断改善'
    if after['CC'] <= max_cc:
        if delta:
            return ('improved' if delta < 0 else 'normal'), '阈值内变化'
        return None
    if status == 'snapshot':
        return 'observe', '存量超限'
    if status == 'added':
        return 'alert', '新增超限'
    if delta > 0:
        return 'alert', '复杂度上升且超限'
    if delta == 0:
        return 'existing', '存量超限未变'
    return 'improved', '复杂度下降，仍超限'


def metric_items(row, limits, source):
    a, b = row['before'], row['after']
    current = b or a

    def emit(kind, reason, rule):
        evidence = None
        if b and not row['ambiguous'] and b[rule] > limits[rule]:
            start = b.get('decorator_line', b['line']) - 1
            if 0 <= start < b['end'] <= len(source):
                body = hashlib.sha256(b''.join(source[start:b['end']])).hexdigest()
                evidence = digest([b['name'], b['signature'], b[rule], body])
        return finding(
            kind,
            rule,
            row['path'],
            current['line'],
            reason,
            name=current['name'],
            evidence=evidence,
            before=a[rule] if a else None,
            after=b[rule] if b else None,
            delta=row['delta'][rule],
        )

    cc = cc_result(row['status'], b, row['delta']['CC'], limits['CC'])
    if cc:
        yield emit(*cc, 'CC')
    for rule in ('NLOC', 'PARAM'):
        if b and b[rule] > limits[rule]:
            yield emit('observe', '核对职责或调用成本', rule)


def compare_diagnostics(ctx, path, pair, sides):
    # Compare full-file diagnostics, including unchanged uses of deleted definitions.
    groups = defaultdict(lambda: [[], []])
    for side, data in enumerate(sides):
        source = lines(pair[side] or b'')
        for code, line, col, message in sorted(data.get('diagnostics', ())):
            symbols = tuple(f['signature'] for f in data['functions'] if f['line'] <= line <= f['end'])
            # Distinguish separate references on one line; indentation alone may shift.
            raw = source[line - 1] if 0 < line <= len(source) else b''
            position = col - (len(raw) - len(raw.lstrip()))
            groups[code, symbols, raw.strip(), position, message][side].append((line, col))
    content = pair[1] or b''
    trimmed = content.lstrip(b'\r\n')
    context = hashlib.sha256(trimmed).hexdigest()
    prefix = content.count(b'\n', 0, len(content) - len(trimmed))
    for (code, symbols, raw, position, message), (old, new) in groups.items():
        kind = ctx.diagnostic(old, new)
        if kind == 'alert' and (ctx.restricted or (pair[0] is None and ctx.lost)):
            kind = 'review'
        if kind == 'deleted' and pair[1] is None and (ctx.restricted or ctx.gained):
            kind = 'review'
        for line, col in new or old:
            yield finding(
                kind,
                code,
                path,
                line,
                DIAGNOSTICS[code],
                side='after' if new else 'before',
                column=col,
                evidence=digest([symbols, context, line - prefix, col, message])
                if len(new) == 1 and len(old) <= 1 and 0 < line <= len(source) else None,
                move_hint=digest([code, raw.hex(), position, message])
                if not ctx.snapshot and not (old and new) else None,
                previous_line=old[0][0] if len(old) == 1 else None,
            )


def mark_possible_moves(items):
    # Compare unmatched evidence across added, deleted and surviving files and renamed owners.
    # Never infer a mapping or hide a finding on the strength of a hint.
    by_hint = defaultdict(list)
    for item in items:
        hint = item.pop('move_hint', None)
        if hint:
            by_hint[hint].append(item)
    for group in by_hint.values():
        if len({i['side'] for i in group}) == 2:
            for item in group:
                item['kind'] = 'review'


def comparison_context(args, names, records):
    lost = gained = False
    added = set()
    for path in names:
        a, b = [records.get((path, i), {}) for i in (0, 1)]
        old, new = group_functions(a), group_functions(b)
        if (a and not b) or old.keys() - new.keys():
            lost = True
        if (b and not a) or new.keys() - old.keys():
            gained = True
        for key in new.keys() - old.keys():
            for f in new[key]:
                added.add(re.split(r'::|\.', f['name'])[-1].encode())
    return Context(args.snapshot, bool(args.path or args.exclude), lost, gained, args.max_cc, added_names=frozenset(added))


def classify(args, pairs, records, gaps):
    functions, items = [], []
    broken = {p for p, _ in gaps if p}
    analysis_gaps = set()
    for (path, side), data in records.items():
        coverage(path, pairs[path][side], data['functions'], analysis_gaps)
    gaps.update(analysis_gaps)
    measurement_gaps = broken | {p for p, _ in analysis_gaps}
    drift = ('', '工作区读取期间变化，需重新扫描') in gaps
    contexts = {}
    for suffix in ('.py', '.java'):
        names = [name for name in pairs if name.endswith(suffix)]
        contexts[suffix] = comparison_context(args, names, records)
    for path, pair in pairs.items():
        ctx = contexts['.py' if path.endswith('.py') else '.java']
        sides = [records.get((path, i), {}) for i in (0, 1)]
        failures = {task for side in sides for task in side.get('failed', ())}
        ctx.uncertain = path in measurement_gaps or drift or 'lizard' in failures
        ctx.diagnostic_gap = path in broken or drift or bool(failures & {'ruff', 'pmd'})
        source = lines(pair[1] or b'')
        for row in compare_functions(ctx, path, pair, sides):
            functions.append(row)
            items.extend(metric_items(row, args.limits, source))
        items.extend(compare_diagnostics(ctx, path, pair, sides))
    mark_possible_moves(items)
    return functions, items
