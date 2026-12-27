"""Read-only review inventory. Completeness of records is not CR approval."""
import argparse
from collections import defaultdict
import difflib
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import environment as env


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def git(*args):
    return env.local_git('.', '-c', 'core.fsmonitor=false', '--literal-pathspecs', *args)


def commit(ref):
    return git('rev-parse', '--verify', '--end-of-options', ref+'^{commit}').decode().strip()


def paths(raw):
    return [os.fsdecode(p) for p in raw.split(b'\0') if p]


def content(mode, oid):
    if mode in ('000000', '160000'):
        return b''
    return git('cat-file', 'blob', oid)


def lines(data):
    parts = data.split(b'\n')
    return [s+b'\n' for s in parts[:-1]] + ([parts[-1]] if parts[-1] else [])


def describe(layer, status, old, new, before, after, left, right):
    # A separate file item covers path, type, mode and whole-file disposition.
    item = dict(layer=layer, status=status, old=old, path=new, before=before, after=after)
    if '160000' in (before[0], after[0]):
        item['kind'] = 'gitlink'
    elif b'\0' in left or b'\0' in right:
        item['kind'] = 'binary'
    else:
        item['kind'] = 'text'
    item['id'] = digest(item)
    yield item
    if item['kind'] != 'text' or left == right:
        return
    # Match within a path and layer only. Coordinates are not stable across edits.
    a, b = lines(left), lines(right)
    for i, j, k, m in ranges(layer, before, after, a, b):
        signature = digest([layer, old, new, before[0], after[0],
                            hashlib.sha256(b''.join(a[i:j])).hexdigest(),
                            hashlib.sha256(b''.join(b[k:m])).hexdigest()])
        hunk = dict(file=item['id'], kind='block', signature=signature, old_range=[i,j], new_range=[k,m])
        yield dict(hunk, id=digest(hunk))


def ranges(layer, before, after, left, right):
    if not left or not right:
        yield 0, len(left), 0, len(right)
        return
    if layer != 'worktree':
        # Blob IDs avoid path quoting, filters and rename-dependent hunk headers.
        patch = git('diff','--no-ext-diff','--no-textconv','--no-color','--text',
                    '--unified=0','--inter-hunk-context=0',before[1],after[1])
        headers = re.findall(rb'^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@',patch,re.M)
        require(headers, 'cannot identify changed blocks')
        for a, x, b, y in headers:
            n, m = int(x or 1), int(y or 1)
            i, k = int(a)-int(n>0), int(b)-int(m>0)
            yield i, i+n, k, k+m
        return

    for tag, i, j, k, m in difflib.SequenceMatcher(None,left,right,autojunk=False).get_opcodes():
        if tag != 'equal':
            yield i, j, k, m


def changes(layer, *refs):
    raw = paths(git('diff', '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                    '--raw', '-z', '--no-abbrev', '-M', *refs, '--'))
    records = iter(raw)
    for header in records:
        x, y, a, b, status = header[1:].split()
        require(status[0] in 'ADMRT', 'unsupported change: '+status)
        old = next(records)
        new = next(records) if status.startswith('R') else old
        yield from describe(layer, status, old, new, [x,a], [y,b], content(x,a), content(y,b))


def workspace(head):
    require(not git('ls-files','-u','-z'), 'unmerged index')
    yield from changes('index', '--cached', '--ita-visible-in-index', head)
    # Read actual bytes, including files marked assume-unchanged. Never follow links.
    entries = {}
    for row in paths(git('ls-files','--stage','-z')):
        prefix, path = row.split('\t',1)
        mode, oid, stage = prefix.split()
        require(stage == '0', 'unmerged index')
        entries[path] = (mode,oid)
    for path in paths(git('ls-files','--others','--exclude-standard','-z')):
        entries[path] = ('000000','')
    for path, (mode, oid) in sorted(entries.items()):
        p = Path(path)
        require(not any(d.is_symlink() for d in p.parents), 'symlink parent: '+path)
        require(mode != '160000', 'worktree submodule requires separate review: '+path)
        if p.is_symlink():
            new, data = '120000', os.fsencode(os.readlink(p))
        elif p.is_file():
            new = '100755' if p.stat().st_mode & stat.S_IXUSR else '100644'
            data = p.read_bytes()
        else:
            require(mode != '000000' and (not p.exists() or p.is_dir()), 'unsupported entry: '+path)
            new, data = '000000', b''
        algo = 'sha256' if len(oid)==64 else 'sha1'
        actual = hashlib.new(algo, b'blob %d\0'%len(data)+data).hexdigest()
        if (mode,oid) == (new,actual):
            continue
        status = 'A' if mode=='000000' else 'D' if new=='000000' else 'M'
        yield from describe('worktree',status,path,path,[mode,oid],[new,actual],content(mode,oid),data)


def spec_digest(name):
    path = Path(name)
    require('..' not in path.parts, 'spec path cannot traverse parents')
    path = path.absolute()
    require(Path.cwd() in path.parents and not any(p.is_symlink() for p in path.parents)
            and not path.is_symlink() and path.is_file(), 'expected regular spec within project')
    return hashlib.sha256(path.read_bytes()).hexdigest()


def acceptance(args):
    """Classify the supplied AC universe independently of the actual Git diff."""
    classified = args.due or args.stage or args.later or args.prior
    require(not classified or args.batch is not None, 'batch classification requires --batch')
    if args.batch is None and not args.all:
        require(not (args.constraint or args.check), 'specify --batch or --all')
        return None
    if args.batch is not None:
        require(args.batch.strip() and args.batch.strip()==args.batch, 'invalid batch')
    names = args.requirement
    require(names and len(set(names))==len(names), 'supply all distinct acceptance IDs')
    require(all(n.strip()==n and '=' not in n for n in names), 'invalid acceptance ID')
    remaining = set(names)
    mapping = {}
    for kind in ('due','stage','later','prior'):
        for value in getattr(args,kind):
            name, sep, detail = value.partition('=')
            require(name in remaining, 'unknown or conflicting acceptance ID: '+name)
            remaining.remove(name)
            if kind=='due':
                require(not sep, 'expected --due ID')
            else:
                require(detail.strip() and detail==detail.strip(), 'expected ID=detail')
                if kind in ('later','prior'):
                    require(detail!=args.batch, 'other batch must differ from current batch')
            mapping[name] = [kind,detail]
    for name in remaining:
        mapping[name] = ['final' if args.all else 'unknown','']
    for kind in ('constraint','check'):
        for name in getattr(args,kind):
            require(name.strip() and name.strip()==name and name not in mapping,
                    'empty or conflicting local check or constraint')
            mapping[name] = [kind,'']
    return dict(mode='all' if args.all else 'batch', batch=args.batch, mapping=mapping)


def requirement_items(meta):
    scope = meta.get('acceptance')
    if scope is None:
        for name in meta['requirements']:
            yield dict(kind='requirement',name=name,id=digest(['requirement',name]))
        return
    for name,(role,detail) in sorted(scope['mapping'].items()):
        if role in ('later','prior','unknown'):
            continue
        item = dict(kind='requirement',name=name,role=role,detail=detail,
                    mode=scope['mode'],batch=scope['batch'])
        yield dict(item,id=digest(item))


def identity(args):
    require(git('rev-parse','--show-prefix') == b'\n', 'run from repository root')
    head = commit('HEAD')
    spec = {name:spec_digest(name) for name in args.spec}
    info = dict(version=2, repo=os.getcwd(), head=head, tree=git('rev-parse',head+'^{tree}').decode().strip(),
                branch=os.fsdecode(git('rev-parse','--abbrev-ref','HEAD').rstrip()),
                spec=spec, target_ref=args.target, source_ref=args.source, requirements=sorted(args.requirement))
    scope = acceptance(args)
    if scope is not None:
        info['acceptance'] = scope
    if args.target:
        require(git('rev-parse','--is-shallow-repository').strip()==b'false','shallow history')
        target = commit(args.target)
        bases = git('merge-base','--all',target,head).decode().split()
        require(len(bases)==1,'ambiguous merge base')
        info.update(base=bases[0],target=target)
        if args.source:
            source = target if args.source=='NEW' else commit(args.source)
            if args.source!='NEW':
                git('merge-base','--is-ancestor',source,head)
            info['source'] = source
    return info


def collect(args):
    meta = identity(args)
    if args.target:
        items = list(changes('branch',meta['base'],meta['head']))
        if args.source:
            for line in git('rev-list','--parents',meta['source']+'..'+meta['head']).decode().splitlines():
                entry = dict(kind='history',commit=line.split()[0],parents=line.split()[1:])
                items.append(dict(entry,id=digest(entry)))
    else:
        items = list(workspace(meta['head']))
        require(items == list(workspace(meta['head'])), 'workspace changed during collection')
    items.extend(requirement_items(meta))
    require(identity(args)==meta, 'candidate changed during collection')
    result = dict(meta=meta,items=items)
    require(len(ids(result))==len(items),'duplicate inventory entry')
    return dict(result,candidate=digest(result))


def ids(scope):
    return {i['id'] for i in scope['items']}


def expand(report):
    if 'single' not in report:
        return report
    require(set(report)=={'candidate','single'}, 'mixed report formats')
    row = report['single']
    require('candidate' not in row and 'unit' not in row, 'unexpected single receipt identity')
    return dict(candidate=report['candidate'], assignments=[dict(unit='main',ids=row['ids'])],
                receipts=[dict(row,unit='main',candidate=report['candidate'])])


def verify(scope, report):
    report = expand(report)
    require(report['candidate']==scope['candidate'], 'stale candidate')
    wanted = ids(scope)
    assigned = {}
    def field(row,key):
        value = row[key]
        require(isinstance(value,str) and value.strip(), 'missing '+key)
        return value
    for row in report['assignments']:
        for key in row['ids']:
            require(key in wanted and key not in assigned,'invalid or duplicate assignment')
            assigned[key] = field(row,'unit')
    done = set()
    for row in report['receipts']:
        require(row['candidate']==scope['candidate'], 'stale receipt')
        for key in ('unit','standards','specification','evidence'):
            field(row,key)
        require(row['status'] in ('reviewed','alternative'), 'incomplete receipt')
        if row['status']=='alternative':
            field(row,'reason')
        for key in row['ids']:
            require(key not in done and assigned.get(key)==row['unit'], 'duplicate or unassigned receipt')
            done.add(key)
    missing = sorted(wanted-done)
    result = dict(records_complete=not missing, missing=missing, recorded=len(done))
    if 'acceptance' in scope['meta']:
        mapping = scope['meta']['acceptance']['mapping']
        unknown = sorted(k for k,v in mapping.items() if v[0]=='unknown')
        active = [i for i in scope['items'] if i['kind']=='requirement']
        no_goal = not any(i['role'] in ('due','stage','check','final') for i in active)
        result.update(unclassified=unknown, no_batch_goal=no_goal,
                      records_complete=not (missing or unknown or no_goal))
    return result


def inventory_delta(scope, previous):
    require(previous['candidate']==digest(dict(meta=previous['meta'],items=previous['items'])), 'invalid prior inventory')
    old, new = previous['meta'],scope['meta']
    require(old['repo']==new['repo'] and bool(old['target_ref'])==bool(new['target_ref']), 'different review scope')
    changed = sorted(k for k in set(old)|set(new) if old.get(k)!=new.get(k))
    result = dict(candidate=scope['candidate'], changed_fields=changed,
                  added=sorted(ids(scope)-ids(previous)), removed=sorted(ids(previous)-ids(scope)),
                  unchanged_ids=sorted(ids(previous)&ids(scope)))
    if 'acceptance' in old or 'acceptance' in new:
        result['removed_requirements'] = sorted(set(old['requirements'])-set(new['requirements']))
    require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['head']) and commit(old['head'])==old['head'],
            'expected a full previous commit ID')
    if old.get('target') != new.get('target'):
        require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['target']) and commit(old['target'])==old['target'],
                'expected a full previous target ID')
    return result


def delta(scope, previous):
    result = inventory_delta(scope,previous)
    old, new = previous['meta'],scope['meta']
    if old.get('target') != new.get('target'):
        result['target_delta'] = list(changes('target',old['target'],new['target']))
    if old['head']!=new['head']:
        result['commit_delta'] = list(changes('revision',old['head'],new['head']))
    return result


def unique_blocks(scope):
    groups = defaultdict(list)
    for item in scope['items']:
        if item['kind']=='block':
            groups[item['signature']].append(item['id'])
    return {sig:keys[0] for sig,keys in groups.items() if len(keys)==1}


def reuse(scope, request):
    """Suggest evidence matches. Never infer unchanged intent or issue approvals."""
    previous, report = request['previous'], expand(request['report'])
    diff = inventory_delta(scope,previous)
    require(previous['meta']['version']==scope['meta']['version'], 'recollect after schema change')
    require(len(previous['items'])==len(ids(previous)), 'duplicate previous ID')
    checked = verify(previous,report)
    available = ids(previous)-set(checked['missing'])
    # Scope changes can preserve code evidence, never a batch acceptance verdict.
    if 'acceptance' in diff['changed_fields']:
        available -= {i['id'] for i in previous['items'] if i['kind']=='requirement'}
    matches = {k:k for k in diff['unchanged_ids'] if k in available}
    old = unique_blocks(previous)
    for sig,key in unique_blocks(scope).items():
        if old.get(sig) in available and key not in matches:
            matches[key] = old[sig]
    reasons = {}
    for group in request.get('confirm',[]):
        reason = group['reason']
        require(isinstance(reason,str) and reason.strip(), 'missing applicability evidence')
        require(group['candidate']==scope['candidate'], 'stale applicability decision')
        require(group['previous']==previous['candidate'], 'wrong evidence source')
        require(group['changed_fields']==diff['changed_fields'], 'unacknowledged change of basis')
        for key in group['ids']:
            require(key in matches and key not in reasons, 'unmatched or duplicate confirmation')
            reasons[key] = reason

    # A partial report is never a pass. Keep the original evidence and its source.
    draft = dict(candidate=scope['candidate'], assignments=[], receipts=[])
    reverse = {matches[k]:k for k in reasons}
    for row in report['receipts']:
        groups = defaultdict(list)
        for key in row['ids']:
            if key in reverse:
                groups[reasons[reverse[key]]].append(key)
        for reason, keys in groups.items():
            current = [reverse[k] for k in keys]
            draft['assignments'].append(dict(unit=row['unit'],ids=current))
            receipt = {k:row[k] for k in ('unit','status','standards','specification','evidence')}
            if row['status']=='alternative':
                receipt['reason'] = row['reason']
            receipt.update(candidate=scope['candidate'],ids=current,
                           origin=dict(candidate=previous['candidate'],ids=keys,reason=reason))
            draft['receipts'].append(receipt)
    return dict(candidate=scope['candidate'],changed_fields=diff['changed_fields'],
                needs_confirmation={k:v for k,v in matches.items() if k not in reasons},
                needs_review=sorted(ids(scope)-set(matches)),removed=diff['removed'],
                draft=draft, missing=verify(scope,draft)['missing'])


def main():
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument('action',choices=['collect','verify','delta','reuse'])
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--target')
    group.add_argument('--worktree',action='store_true')
    p.add_argument('--source', help='old remote source ref, or NEW for a confirmed new branch')
    p.add_argument('--spec',action='append',default=[])
    p.add_argument('--requirement',action='append',default=[])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--batch',metavar='ID',action='append')
    mode.add_argument('--all',action='store_true',help='final acceptance of every supplied requirement')
    for flag in ('due','stage','later','prior','constraint','check'):
        p.add_argument('--'+flag,action='append',default=[],
                       metavar='ID=detail' if flag in ('stage','later','prior') else 'ID')
    args = p.parse_args()
    if args.batch is not None:
        require(len(args.batch)==1, 'choose a single batch')
        args.batch = args.batch[0]
    require(args.source is None or args.source.strip(), 'empty source')
    require(all(name.strip() for name in args.requirement), 'empty requirement')
    require(not args.source or args.target, 'source requires target')
    require(args.worktree or args.target.strip(), 'missing target')
    scope = collect(args)
    result = scope
    if args.action!='collect':
        data = json.load(sys.stdin)
        result = {'verify':verify,'delta':delta,'reuse':reuse}[args.action](scope,data)
    print(json.dumps(result))
    return 0 if result.get('records_complete',True) else 1


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit('review scope unavailable: '+str(error))
