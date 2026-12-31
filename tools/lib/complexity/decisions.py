"""Private dispositions. Reads never initialize or update the store."""

from collections import Counter
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import uuid

from lib.complexity.result import LIMITS, PMD
from lib.complexity.scan import TEST_PMD, TEST_RUFF
from lib.complexity.settings import save_json
from lib.validation import digest, require, unique
from lib.git_ops import git

STATES = {'accepted': '已接受', 'false-positive': '误报', 'deferred': '暂缓', 'pending': '待处理'}
QUIET = set(STATES) - {'pending'}


def now():
    return datetime.now(timezone.utc)


def expiry(value):
    date = datetime.fromisoformat(value[:-1] + '+00:00' if value.endswith('Z') else value)
    require(date.tzinfo is not None, '--until 需要含时区的 ISO 时间')
    return date


def active(record, instant):
    return record['state'] in STATES and (not record['until'] or expiry(record['until']) > instant)


def storage():
    common = Path(os.fsdecode(git('rev-parse', '--git-common-dir')[:-1])).resolve(strict=True)
    home = Path.home().resolve(strict=True)
    folder = home / '.deliverykit' / 'complexity'
    path = folder / (digest(str(common)) + '.json')
    require(not folder.is_relative_to(Path.cwd()) and not folder.is_relative_to(common),
            '个人处置目录必须在仓库外')
    for part in (folder.parent, folder, path):
        require(not part.is_symlink(), '个人处置路径不可包含链接')
    return path


def read(path):
    try:
        require(path.is_file() or not path.exists(), '记录必须是普通文件')
        raw = path.read_text(encoding='utf8')
    except FileNotFoundError:
        return {}
    store = json.loads(raw, object_pairs_hook=unique)
    require(isinstance(store, dict) and isinstance(store.get('records'), dict), '无效记录')
    records = store['records']
    require(store.get('checksum') == digest([path.name, records]), '记录校验失败')
    for rid, r in records.items():
        require(isinstance(r, dict) and rid.startswith('D')
                and all(isinstance(r.get(k), str) for k in
                        ('state', 'path', 'rule', 'fingerprint', 'key', 'scope', 'reason', 'created'))
                and r['state'] in {*STATES, 'resolved', 'revoked'}
                and {'until', 'name', 'value', 'line'} <= r.keys()
                and (r['name'] is None or isinstance(r['name'], str)), '无效处置记录')
        if r['rule'] == 'CPD':
            require(isinstance(r.get('members'), list) and r['path'] in r['members']
                    and all(isinstance(p, str) for p in r['members']), '无效重复组')
        if r['until'] is not None:
            require(isinstance(r['until'], str) and expiry(r['until']), '无效截止时间')
        else:
            require(r['state'] != 'deferred', '暂缓缺少截止时间')
    return records


def update(path, original, records):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        require(path == storage() and original == read(path), '处置已变化，请刷新')
        save_json(path, dict(records=records, checksum=digest([path.name, records])))
    finally:
        os.close(fd)


def rule_key(data, rule, path):
    python = path.endswith('.py')
    tool = 'lizard' if rule in LIMITS else 'pmd' if rule in PMD or rule in TEST_PMD or rule == 'CPD' else 'ruff'
    version = data['python_version' if python else 'java_version']
    parameter = data['thresholds'].get(rule, 100 if rule == 'CPD' else None)
    if rule == 'CPD' and data.get('test_checks', {}).get('paths'):
        # Changing partitions can remove cross-group duplicates without editing code.
        parameter = [parameter, sorted(set(data['test_checks']['paths']))]
    elif rule in TEST_PMD or rule in TEST_RUFF:
        parameter = 'test'
    elif tool in data['profiles'] and rule != 'CPD':
        parameter = data['profiles'][tool]
    if rule in data['project_limits']:
        parameter = [parameter, data['project_limits'][rule]]
    return digest([tool, data['versions'].get(tool), python, version, rule,
                   parameter])


def bind(data, pairs):
    """Use complete member files for CPD. Never suppress uncertain measurements."""
    files = {}
    for item in data['items']:
        evidence = item.pop('evidence', None)
        if item['rule'] == 'CPD':
            for path, _ in item['members']:
                if path not in files:
                    files[path] = hashlib.sha256(pairs[path][1]).hexdigest()
            evidence = digest([item['tokens'], [(p, n, files[p]) for p, n in item['members']]])
        if evidence and not data['counts'].get('gap'):
            key = rule_key(data, item['rule'], item['path'])
            item['fingerprint'] = digest([item['path'], key, evidence])
    counts = Counter(i.get('fingerprint') for i in data['items'])
    for item in data['items']:
        if counts[item.get('fingerprint')] > 1:
            item.pop('fingerprint', None)


def scope(data, args):
    branch = git('rev-parse', '--abbrev-ref', 'HEAD').decode(errors='surrogateescape').rstrip('\n')
    return digest([branch if branch != 'HEAD' else data['head'], data['mode'], args.target,
                   data['paths'], data['duplicates'], *data['exclude']])


def closable(data, records, measurements):
    if not records or data['counts'].get('gap'):
        return []
    # A file absent from a delta has not been measured. A changed fingerprint
    # alone is insufficient: check even functions omitted from the delta.
    present = {(i['path'], i['rule']) for i in data['items'] if i.get('side') == 'after'}
    present.update((path, 'CPD') for item in data['items'] for path, _ in item.get('members', ()))
    for (path, side), result in measurements.items():
        if side:
            for key, limit in data['thresholds'].items():
                if any(f[key] > limit for f in result['functions']):
                    present.add((path, key))
    result = []
    for rid, record in records.items():
        path, rule = record['path'], record['rule']
        test_only = measurements.get((path, 1), {}).get('test_only')
        if test_only and rule not in TEST_PMD and rule not in TEST_RUFF:
            if rule != 'CPD' or data['duplicate_groups'] is None:
                continue
        if (rule in TEST_PMD or rule in TEST_RUFF) and not any(
                Path(path).is_relative_to(p) for p in data.get('test_checks', {}).get('paths', [])):
            continue
        paths = record.get('members', [path])
        if (record['scope'] == data['scope'] and record['key'] == rule_key(data, rule, path)
                and all((p, 1) in measurements and (p, rule) not in present for p in paths)):
            result.append(rid)
    return sorted(result)


def apply(args, data, pairs, measurements):
    bind(data, pairs)
    data['scope'] = scope(data, args)
    records = {}
    if args.ignore_decisions:
        data['decisions'] = 'ignored'
    else:
        try:
            records = read(storage())
            data['decisions'] = 'checked'
        except (ValueError, OSError, RuntimeError):
            data['decisions'] = 'incomplete'
    instant = now()
    opened = {k: v for k, v in records.items() if v['state'] in STATES}
    matches = {v['fingerprint']: (k, v['state']) for k, v in opened.items() if active(v, instant)}
    for item in data['items']:
        if item.get('fingerprint') in matches:
            item['record'], item['state'] = matches[item['fingerprint']]
    data['dispositions'] = dict(Counter(i['state'] for i in data['items'] if 'state' in i))
    data['quiet'] = sum(data['dispositions'].get(s, 0) for s in QUIET)
    # Include unchanged high functions in a changed file when checking closure.
    data['closable'] = closable(data, opened, measurements)
    return records


def create(args, data, records):
    row = next((r for r in data['items'] if r['id'] == args.identifier), None)
    require(row and row.get('fingerprint'), '发现无法唯一核实或覆盖不完整')
    require(args.reason and args.reason.strip() and len(args.reason) <= 500, '请提供 1–500 字理由')
    require(args.state in STATES, '请指定 --state')
    require(args.state != 'deferred' or args.until, '暂缓需要 --until')
    instant = now()
    if args.until is not None:
        require(expiry(args.until) > instant, '截止时间必须在未来')
    for record in records.values():
        if record['state'] in STATES and record['fingerprint'] == row['fingerprint']:
            require(not active(record, instant), '已有有效处置，请先撤销')
    rid = 'D' + uuid.uuid4().hex[:16]
    records[rid] = dict(path=row['path'], rule=row['rule'], name=row.get('name'), line=row['line'],
                        value=row.get('after', row.get('tokens')), fingerprint=row['fingerprint'],
                        key=rule_key(data, row['rule'], row['path']), scope=data['scope'],
                        reason=args.reason, state=args.state, until=args.until, created=instant.isoformat())
    if 'members' in row:
        records[rid]['members'] = sorted({p for p, _ in row['members']})
    return rid


def change(args, original, data=None):
    records = original.copy()
    if args.action == 'set':
        rid = create(args, data, records)
    else:
        rid = args.identifier
        require(rid in records and records[rid]['state'] in STATES, '需要未关闭的记录 ID')
        if args.action == 'resolve':
            require(rid in data['closable'], '需原分支、范围、规则和完整复查，确认问题消失')
        state = 'resolved' if args.action == 'resolve' else 'revoked'
        records[rid] = dict(records[rid], state=state, closed=now().isoformat())
    update(storage(), original, records)
    print(rid, records[rid]['state'])


def entries(args):
    instant = now()
    for rid, r in read(storage()).items():
        if args.rule and args.rule != r['rule']:
            continue
        paths = r.get('members', [r['path']])
        if args.path and not any(Path(name).is_relative_to(p) for name in paths for p in args.path):
            continue
        state = r['state']
        if state in STATES and not active(r, instant):
            state = 'expired'
        yield ' '.join([rid, state, r['rule'], r['path'], str(r['line']), r['name'] or '',
                        str(r['value']), r['created'], r['until'] or '', r['reason']])
