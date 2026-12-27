"""Local event summaries. Only explicit semantic mode may emit filtered user excerpts."""
from collections import Counter, deque
from datetime import datetime, timedelta
import hashlib
from itertools import chain, islice, zip_longest
import json
from pathlib import Path
import re
import environment as env
from adapters import codex, qoder

ROOT = Path(__file__).resolve().parents[1]
TZ = env.TZ
SIGNALS = {
    '摘要优先': '先说结论|先给摘要|简短|太长',
    '需要详解': '展开说|详细解释|详细说明',
    '方案前置': '先出方案|先做方案|先设计|先不改',
    '业务建模': '领域模型|领域建模|业务建模|统一术语',
    '独立核实': '独立核实|独立复核|独立审核|再核实',
    '给出推荐': '给出建议|你推荐|给出推荐|专业建议',
    '范围含混': '范围不清|说不清|不确定范围',
    '验收依据': '验收标准|验收依据|如何验收|怎么验收',
    '明确纠正': '你误解了|我的意思是|理解错了|不对，',
}


def belongs(project, cwd):
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return False
    path = Path(cwd).resolve(strict=True)
    if not path.is_dir() or not path.is_relative_to(project):
        return False
    while path != project:
        if (path / '.git').exists() or (path / '.git').is_symlink():
            return False
        path = path.parent
    return True


def timestamp(value):
    dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if dt.tzinfo is None:
        raise ValueError('timezone required')
    return dt.astimezone(TZ)


def baseline(root=ROOT, host=None):
    """Only a locally recorded link for this exact ruleset is evidence of activation."""
    from upstream import snapshot
    if not (root/'.deliverykit/activation.json').is_file() or (root/'.deliverykit').is_symlink() or (root/'.deliverykit/activation.json').is_symlink():
        raise ValueError('no activation')
    records = json.loads((root/'.deliverykit/activation.json').read_text())
    active = []
    version = snapshot()
    for folder in set(env.HOSTS.values()):
        if host and folder != env.HOSTS[host]:
            continue
        path = Path.home()/folder/'delivery-mode'
        record = records.get(str(path),{})
        if (path.is_symlink() and path.resolve() == root/'skills/delivery-mode'
                and record.get('snapshot') == version):
            active.append(timestamp(record['since']))
    if not active:
        raise ValueError('no matching local activation')
    return max(active)


def window(days, now, anchor=None):
    if not 1 <= days <= 90 or (anchor and anchor >= now):
        raise ValueError('invalid window')
    limit = now - timedelta(days=days)
    return max(limit, anchor) if anchor else limit, bool(anchor and anchor < limit)


def session(path, project):
    path = path.absolute()
    if any(p.is_symlink() for p in (path, *path.parents)) or not path.is_file():
        raise ValueError('unsupported file')
    records, gaps = [], 0
    with path.open('rb') as stream:
        first = json.loads(stream.readline())
        prefix = []
        ide = first['type'] == 'session_meta' and 'sessionId' in first
        if ide:
            if 'payload' in first or 'session_id' in first or first['data']['meta_type'] != 'session_info':
                raise ValueError('ambiguous session header')
            # Some IDE headers omit cwd. Require attributed rows, never trust the folder name.
            if 'cwd' not in first:
                prefix.append(stream.readline())
            cwd = json.loads(prefix[0])['cwd'] if prefix else first['cwd']
            meta = dict(id=first['sessionId'],cwd=cwd)
            host = 'qoder'
        elif first['type'] == 'system' and first.get('subtype') == 'init':
            meta = dict(id=first['session_id'],cwd=first['cwd'])
            host = 'qoder'
        elif first['type'] in ('session_meta','deliverykit.capture'):
            meta = first['payload']
            host = 'codex' if first['type']=='session_meta' else meta.get('host','codex')
        else:
            raise ValueError('missing attribution')
        if host not in ('codex','qoder'):
            raise ValueError('unknown adapter')
        if not belongs(project, meta['cwd']) or not isinstance(meta['id'], str) or not meta['id']:
            raise ValueError('invalid attribution')
        for raw in chain(prefix, stream):
            try:
                event = json.loads(raw)
            except (UnicodeError, ValueError):
                # Cannot rule out a lost project switch.
                raise ValueError('incomplete attribution')
            if not isinstance(event,dict):
                raise ValueError('invalid event')
            if ide and ('cwd' not in event or event.get('sessionId') != meta['id']):
                raise ValueError('missing Qoder IDE attribution')
            body = event.get('payload', {})
            if not isinstance(body, dict):
                raise ValueError('invalid payload')
            if (event.get('type') in ('session_meta', 'deliverykit.capture') or
                    (event.get('type') == 'system' and event.get('subtype')=='init')):
                raise ValueError('multiple sessions')
            for item in (event, body, event.get('item', {}), event.get('message') if isinstance(event.get('message'),dict) else {}):
                if host == 'qoder' and 'sessionId' in item and item['sessionId'] != meta['id']:
                    raise ValueError('mixed Qoder sessions')
                if 'session_id' in item and item['session_id'] != meta['id']:
                    raise ValueError('mixed sessions')
                if 'cwd' in item and not belongs(project, item['cwd']):
                    raise ValueError('mixed project')
            if event.get('type') == 'thread.started' and 'thread_id' not in event:
                raise ValueError('wrong thread')
            if 'thread_id' in event and event['thread_id'] != meta['id']:
                raise ValueError('mixed sessions')
            if event.get('type') == 'turn_context' and 'cwd' not in body:
                raise ValueError('unknown turn attribution')
            if not isinstance(event.get('event_id'),(str,int,type(None))):
                raise ValueError('invalid event id')
            if 'type' not in event:
                gaps += 1
                continue
            if host == 'qoder' and 'session_id' not in event and first['type']=='system':
                raise ValueError('missing session identity')
            event['_host'] = host
            records.append(event)
    return (host,meta['id']), records, gaps


def normalized(event):
    adapter = qoder if event.get('_host') == 'qoder' else codex
    try:
        return adapter.normalize(event)
    except (AttributeError,ValueError,TypeError,KeyError):
        return [('gap',)]


def aggregate(records, gaps=0):
    counts = Counter()
    pending, completed, seen = {}, set(), set()
    end = 'unknown'
    fingerprints, failed, targets = {}, set(), set()
    activity = Counter()
    first = last = None
    for event in records:
        identity = event.get('event_id')
        if not identity and event.get('timestamp'):
            identity = hashlib.sha256(json.dumps(event, sort_keys=True).encode()).digest()
        if identity and identity in seen:
            continue
        if identity:
            seen.add(identity)
        when = event_time(event)
        if when is not None:
            first = when if first is None else min(first,when)
            last = when if last is None else max(last,when)
        for row in normalized(event):
            kind = row[0]
            if kind in ('start','input'):
                counts['inputs'] += int(kind == 'input')
                end = 'unknown'
            elif kind == 'end':
                end = 'completed' if row[1] else 'failed'
                counts['errors'] += int(not row[1])
            elif kind == 'error':
                counts['errors'] += 1
            elif kind == 'other':
                counts['unclassified_items'] += 1
            elif kind == 'call' and isinstance(row[1],(str,int,tuple)) and row[1]:
                if row[1] not in pending and row[1] not in completed:
                    counts[row[2]] += 1
                    pending[row[1]] = row[2]
                    activity['calls'] += 1
                    if len(row) == 5 and row[3] and row[4]:
                        # Equality within this session only. Never export names, arguments or hashes.
                        fingerprint = hashlib.sha256(json.dumps(row[3:],sort_keys=True).encode()).digest()
                        fingerprints[row[1]] = fingerprint
                        if fingerprint in failed:
                            activity['retries_after_failure'] += 1
                            failed.remove(fingerprint)
                        if row[2] == 'write_attempts' and isinstance(row[4],dict):
                            target = row[4].get('file_path')
                            if isinstance(target,str) and target:
                                if target in targets:
                                    activity['repeat_write_targets'] += 1
                                targets.add(target)
            elif kind == 'result' and isinstance(row[1],(str,int,tuple)) and row[1]:
                call, success = row[1:]
                if call in completed:
                    continue
                completed.add(call)
                key = pending.pop(call,None)
                fingerprint = fingerprints.pop(call,None)
                if fingerprint and success is False:
                    failed.add(fingerprint)
                if not key:
                    gaps += 1
                if key == 'write_attempts':
                    counts['write_ok' if success is True else 'write_failed' if success is False else 'write_unknown'] += 1
                counts['errors'] += int(success is False)
            else:
                gaps += 1
    counts['write_unknown'] += sum(v == 'write_attempts' for v in pending.values())
    if first is not None and last > first:
        activity['event_span_seconds'] = (last-first).total_seconds()
    return dict(activity=dict(activity), observed={k:v for k,v in counts.items() if v}, gaps=gaps, pending=len(pending),
                end=end, scope='只计可识别事件，缺项不可判定')


def event_time(event):
    try:
        return timestamp(event['timestamp'])
    except (AttributeError, KeyError, ValueError, OverflowError, TypeError):
        return None


# Skip likely pasted context, secrets and identifiers. This is not an anonymity guarantee.
SENSITIVE = re.compile(
    r'(?i)password|passwd|secret|token|bearer|api[ _-]?key|cookie|authorization|'
    r'密钥|验证码|密码|口令|凭据|身份证|sk-|PRIVATE KEY|[=/\\@]|[A-Za-z0-9_-]{20,}|'
    r'\d{4,}|(?:\d+\.){3}\d+|[\x00-\x1f\x7f]|[\u200b-\u200f\u202a-\u202e\u2066-\u2069]')


def event_types(event):
    return [row[0] for row in normalized(event)] or ['other']


def signals(paths, project, start, now, *, semantic=False, focus=None, limit=24):
    if not 1 <= limit <= 100 or (focus is not None and (not focus or not semantic)):
        raise ValueError('invalid excerpt settings')
    hits = {key:set() for key in SIGNALS}
    accepted, messages = set(), set()
    gaps = rejected = untimed = duplicate = 0
    summaries, pools = [], []
    focused = None
    unclassified = {}
    for number,path in enumerate(paths,1):
        try:
            sid, records, lost = session(path, project)
        except (ValueError, KeyError, TypeError, OSError, AttributeError, RuntimeError, OverflowError):
            rejected += 1
            continue
        if sid in accepted:
            duplicate += 1
            continue
        accepted.add(sid)
        gaps += lost
        timed = []
        for index,event in enumerate(records,1):
            dt = event_time(event)
            if dt is None:
                untimed += 1
            elif start < dt <= now:
                timed.append((index,dt,event))
        if not timed:
            continue
        ref = f'S{number}'
        stats = aggregate([event for _,_,event in timed])
        summaries.append(dict(ref=ref,host=sid[0],events=len(timed),observed=stats['observed'],
                              activity=stats['activity'],pending=stats['pending'],gaps=stats['gaps']))
        pool = []
        for pos,(index,dt,event) in enumerate(timed):
            inputs = [r[1] for r in normalized(event) if r[0]=='input']
            if len(inputs)!=1:
                continue
            text = inputs[0]
            if (not isinstance(text, str) or not text.strip() or len(text)>400 or
                    re.search(r'(?m)^\s*[>#]|[`"“”<>]|引用|AGENTS\.md|\n', text)):
                gaps += 1
                continue
            key = (sid, dt, hashlib.sha256(text.encode()).digest())
            if key in messages:
                continue
            messages.add(key)
            matched = False
            for label, pattern in SIGNALS.items():
                if re.search(pattern, text):
                    matched = True
                    hits[label].add((sid, dt.date()))
            if not semantic or SENSITIVE.search(text) or not text.isprintable():
                continue
            evidence = dict(ref=f'{ref}:E{index}',day=dt.date().isoformat(),host=sid[0],
                            excerpt=text[:160],truncated=len(text)>160)
            if not matched:
                unclassified[evidence['ref']] = evidence
            if focus == evidence['ref']:
                # Adjacent event kinds only, never tool output or other message text.
                evidence['context'] = [dict(event=i,kinds=event_types(e))
                                       for i,_,e in timed[max(0,pos-3):pos+4]]
                focused = evidence
            pool.append(evidence)
        if pool:
            pools.append(pool)
    result = {}
    for label, pairs in hits.items():
        sessions = len({s for s,d in pairs})
        days = len({d for s,d in pairs})
        if pairs:
            result[label] = dict(sessions=sessions, days=days, repeated=sessions>=2 and days>=2)
    report = dict(start=start.isoformat(), end=now.isoformat(), sessions=len(accepted),
                  eligible=len(messages), rejected=rejected, duplicate=duplicate, gaps=gaps,
                  untimed=untimed, in_window=len(summaries), summaries=summaries,
                  hosts=dict(Counter(sid[0] for sid in accepted)),
                  signals=result if messages else '不可判定')
    if semantic:
        total = sum(map(len,pools))
        if focus:
            if not focused:
                raise ValueError('unavailable evidence')
            sample = [focused]
        else:
            # Round-robin across sessions; distribute picks across each conversation.
            pools.sort(key=lambda pool: pool[0]['day'])
            rows = zip_longest(*[spread(pool) for pool in spread(pools)])
            sample = list(islice((x for row in rows for x in row if x is not None),limit))
            # Keep one discovery slot even if all early samples match known signals.
            if unclassified and not any(x['ref'] in unclassified for x in sample):
                sample[-1] = next(iter(unclassified.values()))
        report.update(excerpts=sample,available=total,omitted=total-len(sample),
                      filtered=len(messages)-total)
    return report


def spread(items):
    """Cover the start, end, then middle portions before taking adjacent samples."""
    if items:
        yield items[0]
    if len(items)>1:
        yield items[-1]
    ranges = deque([(1,len(items)-1)])
    while ranges:
        lo,hi = ranges.popleft()
        if lo < hi:
            mid = (lo+hi)//2
            yield items[mid]
            ranges.extend([(lo,mid),(mid+1,hi)])
