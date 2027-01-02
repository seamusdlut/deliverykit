"""Local event summaries. Only explicit semantic mode may emit filtered user excerpts."""
from collections import Counter, deque
from datetime import datetime, timedelta
import hashlib
from itertools import chain, islice, zip_longest
import json
from pathlib import Path
import re
import environment as env
from . import coverage, segments, sources, workflow
from .activity import Activity, HostStreaks
from .adapters import codex, qoder

ROOT = Path(__file__).resolve().parents[3]
TZ = env.TZ
SIGNALS = {
    '摘要优先': '先说结论|先给摘要|简短|太长',
    '需要详解': '展开说|详细解释|详细说明',
    '方案前置': '先出方案|先做方案|先设计|先不改',
    '业务建模': '领域模型|领域建模|业务建模|统一术语',
    '独立核实': '独立核实|独立复核|独立审核|再核实',
    '给出推荐': r'给出(?:你的?)?(?:专业的?)?(?:建议|推荐)|你推荐|你有(?:什么)?专业的?建议|专业的?建议(?:是什么|呢|[?？])',
    '暂缓决定': r'暂缓|暂不(?:做|处理|修复|实施)|后续再(?:讨论|处理)|先不处理',
    '核实后执行': r'(?:核实|确认|检查).{0,24}(?:再|则|后|按|有问题就).{0,12}(?:修复|处理|修改|优化)',
    '再次审核': r'(?:重新|再).{0,10}审核|复审|重新审查|(?i:\bre cr\b)',
    '结果未生效': r'(?:还是|仍然|依然).{0,12}(?:失败|报错|不生效|没生效|不行)|没有生效',
    '范围含混': '范围不清|说不清|不确定范围',
    '验收依据': '验收标准|验收依据|如何验收|怎么验收',
    '明确纠正': r'^(?:你(?:误解了|理解错了)|(?:理解错了|不对)(?=[，,！!。；;\s]|$))',
    '补充说明': '我的意思是|补充一下|进一步说明',
    '承诺后反馈': r'你(?:刚才|之前)?(?:说|表示|回复)(?:(?!等到|如果|还没|没有|尚未).){0,12}(?:已(?:经)?(?:修复|完成|解决)|修好了)',
}


ADOPT = re.compile(r'按(?:照)?(?:你的?)?(?:专业)?建议(?:进行)?(?:处理|优化|修复|修改|更新|实施|执行|来)')


def intent_labels(text):
    labels = set()
    for sentence in re.split(r'(?<=[。！；;\n!?？])',text):
        sentence = sentence.strip()
        factual = re.split(r'如果|假如|假设|(?<!主)要是|万一',sentence,maxsplit=1)[0]
        found = {label for label,pattern in SIGNALS.items()
                 if re.search(pattern,factual if label in ('结果未生效','承诺后反馈') else sentence)}
        first = re.split(r'[，,]',sentence,maxsplit=1)[0].rstrip()
        if first.endswith(('吗','么','？','?')):
            found.discard('明确纠正')
        if '结果未生效' not in found:
            found.discard('承诺后反馈')
        labels.update(found)
    if '明确纠正' in labels:
        labels.discard('补充说明')
    for match in ADOPT.finditer(text):
        prefix = text[:match.start()].rstrip()
        if prefix.endswith(('不','别','不要','不用','无需','能否','是否','要不要')):
            continue
        if re.match(r'\s*(?:吗|么|[?？])',text[match.end():]):
            continue
        partial = prefix.endswith(('其余','其它','其他','剩下的','其他的','其它的','其余的'))
        labels.add('部分采纳' if partial else '采纳建议')
    return labels


def belongs(project, cwd):
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        return False
    path = Path(cwd).resolve(strict=True)
    roots = project if isinstance(project,tuple) else (project,)
    if not path.is_dir() or not any(path.is_relative_to(root) for root in roots):
        return False
    while path not in roots:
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


def session(path, project, *, header_only=False, fingerprints=None):
    path = path.absolute()
    records, gaps = [], 0
    with sources.open_log(path, header_only) as stream:
        header = stream.readline()
        first = json.loads(header)
        prefix = []
        ide = first['type'] == 'session_meta' and 'sessionId' in first
        native = first['type'] == 'workspace-directories'
        if native:
            directories = first['directories']
            if not isinstance(directories,list) or not directories:
                raise ValueError('missing Qoder workspace')
            meta = dict(id=first['sessionId'],cwd=directories[0])
            host = 'qoder'
            prefix.append(header)  # Validate all roots, including subsequent declarations.
        elif ide:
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
        if host == 'codex' and codex.is_subagent(meta.get('source')):
            raise ValueError('not a main session')
        if not isinstance(meta['id'], str) or not meta['id']:
            raise ValueError('invalid identity')
        if not belongs(project, meta['cwd']):
            raise ValueError('invalid attribution')
        if header_only:
            return host,meta['id']
        if fingerprints is not None and not native:
            fingerprints.append(hashlib.sha256(header.rstrip(b'\r\n')).digest())
        snapshots, messages = set(), Counter()
        for raw in chain(prefix, stream):
            if fingerprints is not None:
                fingerprints.append(hashlib.sha256(raw.rstrip(b'\r\n')).digest())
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
                    (not native and event.get('type') == 'workspace-directories') or
                    (event.get('type') == 'system' and event.get('subtype')=='init')):
                raise ValueError('multiple sessions')
            nested = codex.completed_item(event) if host=='codex' else {}
            if (host=='codex' and event.get('type')=='response_item' and
                    body.get('type') in ('function_call','custom_tool_call') and
                    body.get('name') in ('exec_command','shell_command','shell')):
                arguments = workflow.object_value(body.get('arguments',body.get('input')))
                for field in ('workdir','cwd'):
                    directory = codex.local_path(arguments.get(field))
                    if directory is not None and not belongs(project,directory):
                        raise ValueError('mixed command project')
            for item in (event, body, nested, event.get('item', {}), event.get('message') if isinstance(event.get('message'),dict) else {}):
                if host == 'qoder' and 'sessionId' in item and item['sessionId'] != meta['id']:
                    raise ValueError('mixed Qoder sessions')
                if 'session_id' in item and item['session_id'] != meta['id']:
                    raise ValueError('mixed sessions')
                if 'cwd' in item and not belongs(project, codex.local_path(item['cwd']) if item is nested else item['cwd']):
                    raise ValueError('mixed project')
            if event.get('type') == 'thread.started' and 'thread_id' not in event:
                raise ValueError('wrong thread')
            if 'thread_id' in event and event['thread_id'] != meta['id']:
                raise ValueError('mixed sessions')
            if event.get('type') == 'turn_context' and 'cwd' not in body:
                raise ValueError('unknown turn attribution')
            if not isinstance(event.get('event_id'),(str,int,type(None))):
                raise ValueError('invalid event id')
            if host == 'qoder' and 'session_id' not in event and first['type']=='system':
                raise ValueError('missing session identity')
            if native:
                kind = event.get('type')
                if kind == 'file-history-snapshot':
                    key = event.get('messageId')
                    if (not isinstance(key,str) or not key.strip() or event.get('isSidechain',False) is not False
                            or event.get('entrypoint','cli')!='cli'):
                        raise ValueError('invalid Qoder snapshot')
                    snapshots.add(key)
                    continue
                if event.get('sessionId') != meta['id'] or event.get('isSidechain',False) is not False:
                    raise ValueError('invalid Qoder main session')
                if kind == 'workspace-directories':
                    roots = event.get('directories')
                    if not isinstance(roots,list) or not roots or not all(belongs(project,d) for d in roots):
                        raise ValueError('mixed Qoder workspace')
                if kind in qoder.METADATA:
                    continue
                if 'cwd' not in event or event.get('entrypoint') != 'cli' or event.get('isSidechain') is not False:
                    raise ValueError('missing Qoder CLI attribution')
                if kind in ('user','assistant') and isinstance(event.get('message'),dict):
                    uid = event.get('uuid')
                    if isinstance(uid,str):
                        messages[uid] += 1
                if kind == 'attachment':
                    continue
            if 'type' not in event:
                gaps += 1
                continue
            event['_native_cli'] = native
            event['_host'] = host
            if nested.get('id') and isinstance(nested['id'],str):
                event['event_id'] = ('codex-item',nested['id'])
            records.append(event)
    if any(messages[key]!=1 for key in snapshots):
        raise ValueError('ambiguous or missing Qoder snapshot owner')
    if native and not any(e['type'] in ('user','assistant') for e in records):
        raise ValueError('missing Qoder messages')
    return (host,meta['id']), records, gaps


def normalized(event):
    adapter = qoder if event.get('_host') == 'qoder' else codex
    try:
        return adapter.normalize(event)
    except (AttributeError,ValueError,TypeError,KeyError):
        return [('gap',)]


def valid_call_id(value):
    # JSON booleans compare equal to integer keys in Python.
    if isinstance(value,str):
        return bool(value.strip())
    if isinstance(value,tuple):
        return len(value)==2 and value[0]=='item' and valid_call_id(value[1])
    return type(value) is int and value!=0


def aggregate(records, gaps=0, *, indices=None, labels=None, host=None):
    flow = workflow.Workflow(labels)
    if host is None and isinstance(records,list) and records:
        host = records[0].get('_host')
    adapter = qoder if host=='qoder' else codex
    counts = Counter()
    completed, seen = set(), set()
    end = 'unknown'
    evidence = Activity()
    streaks = HostStreaks()
    metrics = coverage.Coverage()
    boundaries = segments.Boundaries(flow,metrics.data['compaction'],adapter.supports_compaction({}))
    pending = metrics.calls
    activity = evidence.counts
    first = last = None
    for index,event in (enumerate(records,1) if indices is None else zip(indices,records)):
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
        if flow.compaction_status=='unsupported' and adapter.supports_compaction(event):
            flow.compaction_status = 'not_observed'
        for row in normalized(event):
            kind = row[0]
            prior_segment = flow.segment
            if boundaries.consume(index,row):
                if flow.segment!=prior_segment:
                    streaks.reset()
                continue
            if kind in ('input','end'):
                streaks.reset()
            if kind=='call' and row[2]=='shell_calls' and not valid_call_id(row[1]):
                streaks.reset()
            if kind=='result' and not valid_call_id(row[1]):
                streaks.reset()
                metrics.data['unmatched_results'] += 1
                gaps += 1
                continue
            if kind in ('start','input'):
                counts['inputs'] += int(kind == 'input')
                end = 'unknown'
            elif kind == 'selection':
                flow.select(index,row[1])
            elif kind == 'wrapper' and isinstance(row[1],str) and row[1]:
                # exec is a transport envelope. Its child items carry the actual actions.
                completed.add(row[1])
            elif kind == 'end':
                end = 'completed' if row[1] else 'failed'
                counts['errors'] += int(not row[1])
            elif kind == 'error':
                counts['errors'] += 1
            elif kind == 'other':
                counts['unclassified_items'] += 1
            elif kind == 'call' and valid_call_id(row[1]):
                if row[1] not in pending and row[1] not in completed:
                    counts[row[2]] += 1
                    args = row[4] if len(row)==5 else None
                    target = workflow.file_target(args) if row[2] in ('read_calls','write_attempts') else None
                    if len(row)==4 and row[2]=='write_attempts' and len(row[3])==1:
                        target = row[3][0]
                    target = target if isinstance(target,str) and target else None
                    metrics.call(row[1],row[2],target,flow.segment)
                    if row[2]=='shell_calls':
                        streaks.start(row[1],args)
                    activity['calls'] += 1
                    if len(row)==5:
                        flow.call(index,row[1],row[3],row[4])
                        if row[3] and row[4]:
                            evidence.call(index,row[1],row[2],row[3],row[4])
                if len(row)==4 and row[2]=='write_attempts' and row[3] and row[1] not in completed:
                    evidence.record_targets(index,row[1],row[3])
            elif kind == 'result':
                call, success, output = row[1:]
                if call in completed:
                    continue
                completed.add(call)
                request = pending.get(call)
                key = request.kind if request else None
                reason = None
                if key:
                    result = (qoder.native_result(event,key,success,request.target,output) if event.get('_native_cli')
                              else coverage.Result(success,'status' if success is not None else 'missing_status',
                                   'interrupted' if adapter is codex and key=='shell_calls'
                                   and codex.interrupted(event) else ''))
                    reason = metrics.result(call,result,output,flow.segment)
                    if key=='shell_calls':
                        streaks.finish(call,result,reason)
                    success = result.success
                if key and event.get("_native_cli"):
                    activity["results"] += 1
                    if success is None:
                        activity['unknown_results'] += 1
                flow.result(index,call,success,output,reason=reason)
                evidence.result(call,key,success,output,reason)
                if not key:
                    streaks.reset()
                    metrics.data["unmatched_results"] += 1
                    gaps += 1
                if key == 'write_attempts':
                    counts['write_ok' if success is True else 'write_failed' if success is False else 'write_unknown'] += 1
                counts['errors'] += int(success is False)
            else:
                gaps += 1
    counts['write_unknown'] += sum(v.kind == 'write_attempts' for v in pending.values())
    if first is not None and last > first:
        activity['event_span_seconds'] = (last-first).total_seconds()
    metrics.data['host_streaks'] = streaks.counts
    metrics.data['files'].update(evidence.edit_counts)
    metrics.data['retry_outcomes'] = evidence.retry_outcomes
    for reason in evidence.retry_causes.values():
        metrics.data['retry_outcomes'][reason]['pending'] += 1
    workflow_report = flow.report()
    metrics.skills(workflow_report)
    return dict(coverage=metrics.report(counts["inputs"],gaps),
                activity=dict(activity), retries=evidence.report(), retry_reasons=dict(evidence.retry_reasons), repeat_context=evidence.repeat_context(workflow_report),
                observed={k:v for k,v in counts.items() if v}, gaps=gaps, pending=len(pending),
                end=end, workflow=workflow_report, scope='只计可识别事件，缺项不可判定')


def event_time(event):
    try:
        value = event['timestamp']
        if event.get('_native_cli') and type(value) is int and 10**12 <= value < 10**13:
            return datetime.fromtimestamp(value/1000,TZ)
        return timestamp(value)
    except (AttributeError, KeyError, ValueError, OverflowError, TypeError, OSError):
        return None


# Skip likely pasted context, secrets and identifiers. This is not an anonymity guarantee.
SENSITIVE = re.compile(
    r'(?i)password|passwd|secret|token|bearer|api[ _-]?key|cookie|authorization|'
    r'密钥|验证码|密码|口令|凭据|身份证|sk-|PRIVATE KEY|[=/\\@]|[A-Za-z0-9_-]{20,}|'
    r'\d{4,}|(?:\d+\.){3}\d+|[\x00-\x1f\x7f]|[\u200b-\u200f\u202a-\u202e\u2066-\u2069]')


def event_types(event):
    return [row[0] for row in normalized(event)] or ['other']


def signals(paths, project, start, now, *, semantic=False, focus=None, limit=24, labels=None):
    labels = labels or workflow.Labels()
    if not 1 <= limit <= 100 or (focus is not None and (not focus or not semantic)):
        raise ValueError('invalid excerpt settings')
    hits = {key:set() for key in (*SIGNALS,'采纳建议','部分采纳')}
    accepted, messages = set(), set()
    gaps = untimed = duplicate = 0
    rejections = Counter()
    summaries, pools = [], []
    focused = None
    unclassified = {}
    # Group headers first so only duplicate sessions need a prefix comparison.
    groups = {}
    errors = (ValueError, KeyError, TypeError, OSError, AttributeError, RuntimeError, OverflowError)
    for number,path in enumerate(paths,1):
        try:
            sid = session(path,project,header_only=True)
            # Discovered paths carry authorization by host. Explicit paths are autodetected.
            if isinstance(paths,dict) and paths[path]!=sid[0]:
                raise sources.SourceError('host_mismatch')
            groups.setdefault(sid,[]).append((number,path))
        except errors as exc:
            rejections[sources.rejection(exc)] += 1
    conflicts = 0
    for sid,files in groups.items():
        best = None
        conflict = False
        for number,path in files:
            hashes = [] if len(files)>1 else None
            try:
                actual, rows, missing = session(path,project,fingerprints=hashes)
                if actual!=sid:
                    raise ValueError('changed session identity')
            except errors as exc:
                rejections[sources.rejection(exc)] += 1
                continue
            if best is not None:
                duplicate += 1
                prior = best[3]
                if any(a!=b for a,b in zip(prior,hashes)):
                    conflict = True
                if len(hashes)<=len(prior):
                    continue
            best = number,rows,missing,hashes
        if conflict:
            conflicts += 1
            continue
        if best is None:
            continue
        number,records,lost,_ = best
        accepted.add(sid)
        gaps += lost
        timed = []
        seen_items = set()
        for index,event in enumerate(records,1):
            identity = event.get('event_id')
            if isinstance(identity,tuple):
                if identity in seen_items:
                    continue
                seen_items.add(identity)
            dt = event_time(event)
            if dt is None:
                untimed += 1
            elif start < dt <= now:
                timed.append((index,dt,event))
        if not timed:
            continue
        ref = f'S{number}'
        stats = aggregate((e for _,_,e in timed),indices=(i for i,_,_ in timed),labels=labels,host=sid[0])
        summaries.append(dict(ref=ref,host=sid[0],events=len(timed),observed=stats['observed'],
                              coverage=stats['coverage'],activity=stats['activity'],retries=stats['retries'], retry_reasons=stats['retry_reasons'],
                              repeat_context=stats['repeat_context'],pending=stats['pending'],gaps=stats['gaps'],
                              end=stats['end'],workflow=stats['workflow']))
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
            matched = intent_labels(text)
            for label in matched:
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
                  eligible=len(messages), rejected=sum(rejections.values()),
                  rejection_reasons=dict(rejections), duplicate=duplicate, conflicts=conflicts, gaps=gaps,
                  untimed=untimed, in_window=len(summaries), summaries=summaries,
                  hosts=dict(Counter(sid[0] for sid in accepted)),
                  coverage=coverage.combine(s['coverage'] for s in summaries),
                  workflow=workflow.overview(summaries),signals=result if messages else '不可判定')
    report['test_outcomes'] = Counter(step['test_outcome'] for summary in summaries
                                      for step in summary['workflow']['steps'] if 'test_outcome' in step)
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
