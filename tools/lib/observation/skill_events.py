"""Summarize structured skill evidence. Never execute or resolve logged commands."""
from collections import Counter
from functools import lru_cache
import re
import shlex

import upstream

KINDS = ('method','principle','native')
NAME = re.compile(r'[a-z][a-z0-9_-]{0,63}(?::[a-z][a-z0-9_-]{0,63})?')
SENSITIVE = re.compile(r'(?:(?:^|[:_-])sk-|gh[pousr]_|github_pat_|glpat-|api[-_]?key|token|secret|passw(?:or)?d|[a-f0-9]{20,})')
HASH = re.compile('[a-f0-9]{64}')


@lru_cache(maxsize=1)
def registry():
    # Read the installed catalog only. No Git access or paths taken from logs.
    catalog = dict(method={},principle={},native=upstream.NATIVE)
    try:
        data = upstream.load()
        catalog['method'] = {
            name: dict(origin=m['source'],
                       receipt=(data['sources'][m['source']]['commit'],m['path'],m['sha256']))
            for name,m in data['methods'].items()
        }
        catalog['principle'] = {key:path for path,row in upstream.principles().items() for key in row[:2]}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return catalog


def request(args, snapshot=None, compound=False):
    kind = args[0]
    names = []
    expected = None
    seen = False
    it = iter(args[1:])
    for arg in it:
        if arg in ('-h','--help'):
            return
        if arg.startswith('--'):
            key,eq,value = arg.partition('=')
            # argparse also accepts unambiguous option prefixes such as --exp.
            options = [opt for opt in ('--expect','--seen','--signal','--help') if opt.startswith(key)]
            if len(options)!=1 or options[0]=='--help':
                return
            key = options[0]
            if not eq:
                value = next(it,None)
            if key=='--expect':
                expected = snapshot if value in ('$S','${S}') else value
            if key=='--seen':
                seen = True
        elif arg in registry()[kind] and arg not in names:
            names.append(arg)
    if not names:
        return
    return dict(action=kind,names=names,via='upstream',_seen=seen,_compound=compound,
                _expected=expected if expected and HASH.fullmatch(expected) else None)


def scripted_requests(command):
    """For compound commands require independent receipt evidence at result time."""
    prefix = command.partition('<<')[0]
    if 'tools/upstream.py' not in prefix:
        return
    versions = re.findall(r'(?m)^S=([a-f0-9]{64})$',prefix)
    snapshot = versions[0] if len(versions)==1 else None
    helpers = set(re.findall(r'(?m)^(\w+)\s*\(\)\s*\{\s*python3? [^;\n]*tools/upstream\.py"?'
                             r'\s+"\$@";\s*\}',prefix))
    requests = []
    for line in re.split(r'[;\n]',prefix):
        if not any(' '+k+' ' in line for k in KINDS):
            continue
        try:
            args = shlex.split(line)
        except ValueError:
            continue
        if not args:
            continue
        if args[0] in helpers:
            args = args[1:]
        elif args[0] in ('python','python3'):
            args = [a for a in args[1:] if a not in ('-I','-B')]
            if not args:
                continue
            path = args.pop(0)
            if path!='tools/upstream.py' and not path.endswith('/tools/upstream.py'):
                continue
        else:
            continue
        if args and args[0] in KINDS:
            step = request(args,snapshot,True)
            if step:
                requests.append(step)
    # A shared stdout cannot identify which of two identical requests emitted a header.
    counts = Counter((s['action'],name) for s in requests for name in s['names'])
    for step in requests:
        step['names'] = [n for n in step['names'] if counts[step['action'],n]==1]
        if step['names']:
            yield step


def resolve(step, output, labels):
    kind = step['action']
    snapshot = step.pop('_expected')
    compound = step.pop('_compound')
    seen = step.pop('_seen')
    text = output if isinstance(output,str) else ''
    lines = set(text.splitlines())
    outcomes = {}
    verified = False
    for name in step['names']:
        source = registry()[kind][name]
        matched = False
        if kind=='method' and snapshot:
            matched = upstream.receipt(snapshot,*source['receipt']) in text
            verified |= matched
        header = f'--- {kind} {name} ---' in lines
        if kind!='method':
            header |= 'name: '+source.split('/')[1] in lines
        if compound or step.get('alias'):
            if not (matched or header):
                continue
            status = 'ok'
        elif step['status']=='failed':
            status = 'failed'
        elif matched or header:
            status = 'ok'
        elif seen and step['status']=='ok':
            status = 'skipped' if isinstance(output,str) and not text.strip() else 'unknown'
        else:
            status = step['status']
        outcomes[name] = status
    if not outcomes:
        return False
    if snapshot and (verified or (not compound and step['status']=='ok')):
        labels.attach(step,dict(kit_snapshot=snapshot))
    step['names'] = list(outcomes)
    step['outcomes'] = outcomes
    step.pop('alias',None)
    if compound:
        step['status'] = 'ok'
    return True


def summarize(steps):
    rows = {}
    for step in steps:
        if 'via' not in step:
            continue
        kind = step['action'] if step['action'] in KINDS else 'skill'
        names = step['names'] if kind!='skill' else [step['skill']]
        for name in names:
            key = (kind,name)
            if key not in rows:
                qualified = f'skill:{name}' if kind=='skill' else f'dk:{kind}:{name}'
                rows[key] = dict(kind=kind,name=name,qualified_name=qualified,
                                 count=0,via=Counter(),statuses=Counter(),
                                 segment_counts=Counter(),invocation_segment_counts=Counter())
                if kind=='method':
                    rows[key]['origin'] = registry()['method'][name]['origin']
            row = rows[key]
            row['count'] += 1
            row['via'][step['via']] += 1
            status = step.get('outcomes',{}).get(name,step['status'])
            row['statuses'][status] += 1
            if status=='ok':
                if step['via']=='invoke':
                    row['invocation_segment_counts'][str(step['segment'])] += 1
                elif step['via'] in ('read','upstream'):
                    row['segment_counts'][str(step['segment'])] += 1
    for row in rows.values():
        reads = row['segment_counts']
        row['same_segment_reloads'] = sum(reads.values()) - len(reads)
        row['cross_segment_reloads'] = max(0,len(reads)-1)
    return list(rows.values())
