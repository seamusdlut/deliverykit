"""Read explicitly selected coverage artifacts. Never resolve paths supplied by a report."""

from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from xml.etree import ElementTree as XML

from lib.complexity.result import changed, finding
from lib.complexity.scope import excluded, moves, working_file
from lib.complexity.imports import current
from lib.validation import require, unique
from lib.diff import lines

MAX_BYTES = 32 * 1024 * 1024
INVALID = (ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError, XML.ParseError)


def count(value):
    require(type(value) is int and value >= 0, '无效计数')
    return value


def number(value):
    require(value.isascii() and value.isdecimal() and len(value) <= 10, '无效 XML 计数')
    return int(value)


def line_set(values, size):
    require(isinstance(values, list) and all(0 < count(i) <= size for i in values), '无效行号')
    return set(values)


def python_rows(file, size, branches):
    summary = file['summary']
    omitted = line_set(file['excluded_lines'], size)
    hit = line_set(file['executed_lines'], size) - omitted
    missed = line_set(file['missing_lines'], size) - omitted
    if 'excluded_lines' in summary:
        require(count(summary['excluded_lines']) == len(omitted), '排除行计数不一致')
    require(not hit & missed and count(summary['covered_lines']) == len(hit)
            and count(summary['num_statements']) == len(hit | missed)
            and count(summary['missing_lines']) == len(missed), '行计数不一致')
    rows = {n: (int(n in hit), 0, 0) for n in hit | missed}
    if not branches:
        return rows, False
    try:
        outgoing = []
        for key in ('executed_branches', 'missing_branches'):
            require(isinstance(file[key], list), '缺少分支')
            arcs = set()
            for start, target in file[key]:
                require(count(start) in rows and type(target) is int and 0 < abs(target) <= size,
                        '分支位置无效')
                arcs.add((start, target))
            outgoing.append(arcs)
        covered, missing = outgoing
        require(all(start in hit for start, _ in covered), '已命中分支的起点未执行')
        require(not covered & missing and len(covered) == count(summary['covered_branches'])
                and len(covered | missing) == count(summary['num_branches'])
                and len(missing) == count(summary['missing_branches']), '分支计数不一致')
        hits = Counter(a for a, _ in covered)
        total = Counter(a for a, _ in covered | missing)
        for n in total:
            rows[n] = (rows[n][0], hits[n], total[n])
        return rows, True
    except INVALID:
        return rows, False


def java_counters(file, branch):
    counters = {}
    for node in file.findall('counter'):
        key = node.attrib['type']
        if (key == 'BRANCH') != branch:
            continue
        require(key not in counters, '重复计数')
        counters[key] = (number(node.attrib['covered']), number(node.attrib['missed']))
    return counters


def java_rows(file, size, branches):
    counters = java_counters(file, False)
    rows = {}
    covered = missed = 0
    nodes = file.findall('line')
    for node in nodes:
        n = number(node.attrib['nr'])
        require(0 < n <= size and n not in rows, '重复或越界行号')
        ci, mi = number(node.get('ci', '0')), number(node.get('mi', '0'))
        require(ci + mi > 0, '缺少行指令明细')
        covered += ci
        missed += mi
        rows[n] = (int(ci > 0), 0, 0)
    hits = sum(v[0] for v in rows.values())
    require(counters.get('LINE') == (hits, len(rows) - hits), '缺少行明细')
    if 'INSTRUCTION' in counters:
        require(counters['INSTRUCTION'] == (covered, missed), '指令计数不一致')
    try:
        expected = java_counters(file, True).get('BRANCH', (0, 0))
        taken = untaken = 0
        for n, node in zip(rows, nodes):
            cb, mb = number(node.get('cb', '0')), number(node.get('mb', '0'))
            hit = rows[n][0]
            require(hit or not cb, '已命中分支的起点未执行')
            taken += cb
            untaken += mb
            rows[n] = (hit, cb, cb + mb)
        return rows, expected == (taken, untaken)
    except INVALID:
        return rows, False


class GroupedReport(ValueError):
    pass


def entries(raw, java):
    if not java:
        doc = json.loads(raw.decode('utf8'), object_pairs_hook=unique)
        meta = doc['meta']
        require(meta['format'] in (2, 3) and isinstance(doc['files'], dict), '未知报告格式')
        flag = meta.get('branch_coverage')
        return doc['files'].items(), flag if type(flag) is bool else None
    text = raw.decode('utf8')
    # Remove only the well-known declaration. Reject all other DTDs before XML parsing.
    text = re.sub(r'<!DOCTYPE report PUBLIC "-//JACOCO//DTD Report 1\.[01]//EN" "report\.dtd">', '', text)
    require('\0' not in text and '<!DOCTYPE' not in text and '<!ENTITY' not in text, '不允许 XML 实体')
    doc = XML.fromstring(text)
    require(doc.tag == 'report', '无效 JaCoCo XML')
    # Group labels are arbitrary and cannot identify a checkout's source root.
    if doc.find('.//group') is not None:
        raise GroupedReport
    return ((str(Path(pkg.attrib['name']) / node.attrib['name']), node)
            for pkg in doc.findall('package') for node in pkg.findall('sourcefile')), True


def measure(files, branches, java, root, selected, gaps):
    source = Path.cwd() / root
    matches = {}
    for name, file in files:
        full = source / name
        require('..' not in full.parts and full.is_relative_to(source), '无效源根')
        key = str(full.relative_to(Path.cwd()))
        if key in selected:
            matches[key] = file if key not in matches else None
    reader = java_rows if java else python_rows
    for name, pair in selected.items():
        try:
            yield name, reader(matches[name], len(lines(pair[1])), branches)
        except INVALID:
            gaps.add((name, '覆盖率文件缺失、映射不唯一或行明细无效'))


def metric(covered, total, complete, threshold):
    state = ('unknown' if not complete else 'na' if not total else
             'below' if covered * 100 < total * threshold else 'met')
    return dict(covered=covered, total=total, threshold=threshold, status=state)


def summarize(args, selected, measured, complete, gaps, items, intervals, limits):
    hit = total = cb = branches = 0
    branch_ok = True
    for name, (rows, valid) in measured.items():
        if not valid:
            branch_ok = False
            gaps.add((name, '分支未采集或分支明细不完整'))
        if not args.snapshot:
            rows = {n: rows[n] for a, b in intervals[name] for n in range(a + 1, b + 1) if n in rows}
        for n, (covered, taken, possible) in sorted(rows.items()):
            hit += covered
            total += 1
            if valid:
                cb += taken
                branches += possible
            if not covered or (valid and taken < possible):
                reason = '行未命中' if not covered else '行已命中'
                if valid and possible:
                    reason += f'，分支 {taken}/{possible}'
                items.append(finding('observe', 'COVERAGE', name, n, reason, side='after',
                                     missed_branch=valid and taken < possible))
    prefix = 'min_' if args.snapshot else 'min_diff_'
    complete = complete and len(measured) == len(selected)
    result = {}
    for key, hits, size, valid in [('line', hit, total, complete), ('branch', cb, branches, complete and branch_ok)]:
        if (selected or not complete) and (not measured or key == 'branch' and not any(ok for _, ok in measured.values())):
            hits = size = None
        field = prefix + key
        threshold = args.minimums[field]
        if field in limits:
            threshold = limits[field] if field in args.default_minimums else max(threshold, limits[field])
        result[key] = metric(hits, size, valid, threshold)
    return result


def read_report(name):
    data = working_file(name, MAX_BYTES)
    require(data and len(data) <= MAX_BYTES, '报告缺失或超过 32 MiB')
    return data


def coverage(args, pairs, gaps, items, meta):
    result = {}
    source_gaps = set(gaps)
    for key, (name, root) in args.reports.items():
        java = key == 'jacoco'
        suffix, lang = ('.java', 'java') if java else ('.py', 'python')
        language = {p: pair for p, pair in pairs.items() if p.endswith(suffix)}
        # A file entering the measured module is new to that module.
        scoped = {p: pair for p, pair in language.items() if Path(p).is_relative_to(root)}
        outside = sum(not Path(p).is_relative_to(root) and pair[1] is not None
                      and (args.snapshot or bool(changed(pair)[1])) for p, pair in language.items())
        spec = args.coverage_imports.get(key) if scoped or not args.after_edit else None
        stale = spec and not current(spec, meta)
        if spec and not stale:
            scoped = {p: v for p, v in scoped.items() if not excluded(p, spec['exclude'])
                      and (not spec['include'] or excluded(p, spec['include']))}
        moved, uncertain = moves(scoped)
        destinations = set(moved.values())
        selected = {p: pair for p, pair in scoped.items() if pair[1] is not None and p not in destinations}
        intervals = {}
        if not args.snapshot:
            intervals = {p: changed(pair)[1] for p, pair in selected.items()}
            selected = {p: pair for p, pair in selected.items() if intervals[p]}
        local = set()
        measured = {}
        info = dict(source=key, path=name, root=root, files=len(selected), confirmed=args.confirm_coverage,
                    mode='snapshot' if args.snapshot else 'diff', sha256=None)
        info['outside_root'] = outside
        if info['outside_root'] and not args.bound_reports:
            local.add((name, '部分入选源码不在报告源根内'))
        limits = spec['limits'] if spec and java and not stale else {}
        if spec:
            info['import'] = spec
        if stale:
            info['confirmed'] = False
            local.add((spec['path'], '覆盖率配置变化或缺失，请重新导入'))
        elif selected and not args.confirm_coverage:
            local.add((name, '请核实报告与候选、源根和测试范围后传 --confirm-coverage'))
        elif selected:
            try:
                raw = read_report(name)
                info['sha256'] = hashlib.sha256(raw).hexdigest()
                files, branches = entries(raw, java)
                measured = dict(measure(files, branches, java, root, selected, local))
                if spec and not java and branches is False:
                    limits = spec['limits']
                del raw
            except GroupedReport:
                local.add((name, 'JaCoCo 分组报告无法核实源根，请指定单模块 XML'))
            except INVALID + (OSError,):
                measured.clear()
                local.add((name, '报告缺失、超限、路径或格式无效'))
        if any(not p or p.endswith(suffix) for p, _ in source_gaps) or uncertain.intersection(selected):
            local.add((name, '源码范围不完整或移动归属待核实'))
        info['matched'] = len(measured)
        if spec:
            info['imported_limits'] = limits if args.snapshot else {}
        info.update(summarize(args, selected, measured, not local, local, items, intervals, limits))
        info['reasons'] = sorted({reason for _, reason in local})
        gaps.update(local)
        result[lang] = info
    return result


def summary(key, value):
    state = value['status']
    if state == 'na':
        return key + '不适用'
    if state == 'unknown':
        partial = '' if value['total'] is None else f"（已测{value['covered']}/{value['total']}）"
        return key + '未知' + partial
    hit, size = value['covered'], value['total']
    return f"{key}{hit}/{size} {100 * hit / size:.1f}%（下限{value['threshold']}%）" + ('偏低' if state == 'below' else '')


def headers(data, short):
    for lang, info in data.get('coverage', {}).items():
        mode = '存量' if info['mode'] == 'snapshot' else '增量'
        source = '人工确认' if info['confirmed'] else '未确认'
        outside = f" 源根外{info['outside_root']}" if info['outside_root'] else ''
        if 'import' in info:
            spec = info['import']
            yield ('导入 ' + short(spec['path'], 40) + ' 范围 ' + short(','.join(spec['include']) or info['root'], 40)
                   + ' 排除 ' + short(','.join(spec['exclude']) or '无', 40))
        yield (f"{lang} {mode}覆盖率 源根 {short(info['root'], 60)} {source} 匹配{info['matched']}/{info['files']}{outside} "
               + summary('行', info['line']) + ' ' + summary('分支', info['branch']))


def prioritize(items, records, limit):
    for item in items:
        if item['rule'] != 'COVERAGE':
            continue
        data = records.get((item['path'], 1), {})
        matches = [f for f in data.get('functions', ()) if f['line'] <= item['line'] <= f['end']]
        if len(matches) == 1 and matches[0]['CC'] > limit and 'lizard' not in data.get('failed', []):
            item['hotspot'] = True
            item['reason'] += '，CC ' + str(matches[0]['CC'])


def recheck(meta, items, gaps, candidate_changed):
    for lang, info in meta.get('coverage', {}).items():
        spec = info.get('import')
        if candidate_changed:
            reason = '候选变化'
        elif spec and not current(spec, meta):
            reason = '覆盖率配置变化或缺失，请重新导入'
            gaps.add((spec['path'], reason))
            if reason in info['reasons']:
                continue
        elif info['sha256'] is not None:
            try:
                if hashlib.sha256(read_report(info['path'])).hexdigest() == info['sha256']:
                    continue
            except (OSError, ValueError):
                pass
            reason = '报告在扫描期间变化或不可读，请重新核实'
            gaps.add((info['path'], reason))
        else:
            continue
        suffix = '.java' if lang == 'java' else '.py'
        items[:] = [i for i in items if i['rule'] != 'COVERAGE' or not i['path'].endswith(suffix)]
        info.update(confirmed=False, matched=0)
        info['reasons'].append(reason)
        for key in ('line', 'branch'):
            info[key].update(covered=None, total=None, status='unknown')
