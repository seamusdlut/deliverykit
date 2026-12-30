"""Compare observations without inferring ownership from line numbers."""

import ast
from collections import defaultdict
from dataclasses import dataclass
import re

from review_scope import lines, ranges
from complexity_scan import PMD, RUFF

LIMITS = {'CC': 10, 'NLOC': 50, 'PARAM': 5}
DIAGNOSTICS = {**RUFF, **PMD}


def coverage(path, content, functions, gaps):
    # Independent coverage hints only. Never synthesize a missing measurement.
    if path.endswith('.py'):
        try:
            parsed = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError, UnicodeError):
            gaps.add((path, '本机 Python 无法核实函数范围，请核对解释器版本'))
            return
        starts = {f['line']: f for f in functions}
        for node in ast.walk(parsed):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if node.lineno not in starts:
                gaps.add((path, 'Python 函数未测量'))
            elif node.decorator_list:
                starts[node.lineno]['decorator_line'] = node.decorator_list[0].lineno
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
    uncertain: bool = False

    def status(self, before, after, ambiguous):
        if self.snapshot:
            return 'snapshot'
        if self.uncertain or ambiguous:
            return 'review'
        if not before:
            return 'review' if self.lost or (self.restricted and after['CC'] > LIMITS['CC']) else 'added'
        if not after:
            return 'review' if self.gained or self.restricted else 'deleted'
        return 'matched'

    def diagnostic(self, old, new):
        if self.snapshot:
            return 'observe'
        if self.uncertain or max(len(old), len(new)) > 1:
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


def compare_functions(ctx, path, pair, sides):
    blocks = changed(pair)
    old, new = [group_functions(side) for side in sides]
    extras = [
        [f for k in side.keys() - other.keys() for f in side[k]] for side, other in [(old, new), (new, old)]
    ]
    for a, b, ambiguous in matches(old, new):
        if not ctx.snapshot and not any(f and intersects(f, r) for f, r in zip((a, b), blocks)):
            continue
        status = ctx.status(a, b, ambiguous)
        if (
            status == 'matched'
            and a['CC'] > b['CC']
            and any(shares_block(*vals) for vals in zip((a, b), blocks, extras))
        ):
            status = 'review'
        delta = {k: b[k] - a[k] if status == 'matched' else None for k in LIMITS}
        yield dict(path=path, before=a, after=b, delta=delta, status=status, ambiguous=ambiguous)


def cc_result(status, after, delta):
    if status == 'review':
        return 'review', '来源或对应关系未定，请核实移动、拆合及行为'
    if status == 'deleted':
        return 'deleted', '函数消失，不推断改善'
    if after['CC'] <= LIMITS['CC']:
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


def metric_items(row):
    a, b = row['before'], row['after']
    current = b or a

    def emit(kind, reason, rule):
        return finding(
            kind,
            rule,
            row['path'],
            current['line'],
            reason,
            name=current['name'],
            before=a[rule] if a else None,
            after=b[rule] if b else None,
            delta=row['delta'][rule],
        )

    cc = cc_result(row['status'], b, row['delta']['CC'])
    if cc:
        yield emit(*cc, 'CC')
    for rule in ('NLOC', 'PARAM'):
        if b and b[rule] > LIMITS[rule]:
            yield emit('observe', '核对职责或调用成本', rule)


def compare_diagnostics(ctx, path, pair, sides):
    # Compare full-file diagnostics, including unchanged uses of deleted definitions.
    groups = defaultdict(lambda: [[], []])
    for side, data in enumerate(sides):
        source = lines(pair[side] or b'')
        for code, line, col in sorted(data.get('diagnostics', ())):
            symbols = tuple(f['signature'] for f in data['functions'] if f['line'] <= line <= f['end'])
            evidence = source[line - 1].strip() if 0 < line <= len(source) else b''
            groups[code, symbols, evidence][side].append((line, col))
    for (code, _, _), (old, new) in groups.items():
        kind = ctx.diagnostic(old, new)
        if kind == 'alert' and pair[0] is None and (ctx.restricted or ctx.lost):
            kind = 'review'
        for line, col in new or old:
            yield finding(
                kind,
                code,
                path,
                line,
                DIAGNOSTICS[code],
                column=col,
                previous_line=old[0][0] if len(old) == 1 else None,
            )


def unmatched(pairs, records, side):
    for path in pairs:
        a, b = [records.get((path, i), {}) for i in (side, 1 - side)]
        if group_functions(a).keys() - group_functions(b).keys():
            return True
    return False


def classify(args, pairs, records, gaps):
    functions, items = [], []
    for (path, side), data in records.items():
        coverage(path, pairs[path][side], data['functions'], gaps)
    broken = {p for p, _ in gaps}
    failed = [msg for p, msg in gaps if not p]
    contexts = {}
    for suffix in ('.py', '.java'):
        names = [name for name in pairs if name.endswith(suffix)]
        contexts[suffix] = Context(
            args.snapshot, bool(args.path), unmatched(names, records, 0), unmatched(names, records, 1)
        )
    for path, pair in pairs.items():
        ctx = contexts['.py' if path.endswith('.py') else '.java']
        sides = [records.get((path, i), {}) for i in (0, 1)]
        prefixes = ('python', 'ruff') if path.endswith('.py') else ('java', 'pmd')
        ctx.uncertain = path in broken or any(
            msg.startswith(('lizard', '工作区') + prefixes) for msg in failed
        )
        for row in compare_functions(ctx, path, pair, sides):
            functions.append(row)
            items.extend(metric_items(row))
        items.extend(compare_diagnostics(ctx, path, pair, sides))
    return functions, items
