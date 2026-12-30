"""Read-only review inventory. Completeness of records is not CR approval."""
import argparse
from collections import Counter, defaultdict
import difflib
import hashlib
import json
import os
import re
from pathlib import Path
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import environment as env
from upstream import snapshot, unique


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


# Signals seed counterexamples, never findings. Include removed lines as well.
SIGNALS = {
    'focus': (rb'\.focus\s*\(|aria-invalid|autoFocus', ('first','repeat','target')),
    'input': (rb'\bdisabled\s*=|\breadOnly\s*=|\bsetDisabled\(', ('clear','prefix','complete','blur')),
    'refresh': (rb'\b(?:refresh|refetch|set\w*Preview\w*)\s*\(|\bfresh\.', ('remote','local')),
    'submit': (rb'\b(?:api(?:Patch|Post|Put|Delete)|onSubmit|setSaving|setSubmitting|persisted|setSaved)\b', ('failure','readback','repeat')),
}


def behavior(signal, subject, file_id=None):
    checks = {name: fields for name, (_, fields) in SIGNALS.items()}
    checks.update(risk=('counterexample','protection','outcome'),
                  impact=('producer','consumers','fallback'),
                  preserve=('contract','scenario','baseline','current'))
    require(signal in checks and subject.strip(), 'expected --behavior SIGNAL=subject')
    item = dict(kind='behavior', signal=signal, subject=subject, checks=list(checks[signal]))
    if file_id:
        item['file'] = file_id
    return dict(item,id=digest(item))


def ui_source(path):
    return (path.endswith(('.tsx','.jsx','.vue','.svelte','.js','.ts','.html'))
            and not re.search(r'(?:^|/)(?:__tests__|tests?)/|\.(?:spec|test)\.',path))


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
    signals = set()
    scan = ui_source(new) or ui_source(old)
    for i, j, k, m in ranges(layer, before, after, a, b):
        if scan:
            changed = b''.join(a[i:j]+b[k:m])
            signals.update(name for name,(pattern,_) in SIGNALS.items() if re.search(pattern,changed))
        signature = digest([layer, old, new, before[0], after[0],
                            hashlib.sha256(b''.join(a[i:j])).hexdigest(),
                            hashlib.sha256(b''.join(b[k:m])).hexdigest()])
        hunk = dict(file=item['id'], kind='block', signature=signature, old_range=[i,j], new_range=[k,m])
        yield dict(hunk, id=digest(hunk))
    for name in sorted(signals):
        yield behavior(name,new,item['id'])


def ranges(layer, before, after, left, right):
    if not left or not right:
        yield 0, len(left), 0, len(right)
        return
    if layer not in ('worktree','net'):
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


def untracked_paths():
    # Keep global hooks, filters, aliases and fsmonitor out of review Git.
    # Read only the ignore path, with local configuration taking precedence.
    args = ('config', '--no-includes', '--path', '--get', 'core.excludesFile')
    home = Path.home()
    config = Path(os.environ.get('XDG_CONFIG_HOME') or home / '.config')
    settings = dict(env.ENV, HOME=str(home), XDG_CONFIG_HOME=str(config))
    del settings['GIT_CONFIG_GLOBAL']
    result = subprocess.run([env.GIT, *args], env=settings, capture_output=True)
    require(result.returncode in (0, 1), 'cannot resolve Git ignore file')
    ignore = os.fsdecode(result.stdout.removesuffix(b'\n')) if not result.returncode else str(config/'git/ignore')
    return paths(git('-c', 'core.excludesFile='+ignore, 'ls-files', '--others', '--exclude-standard', '-z'))


def workspace(head, base=None, *, status_only=False):
    require(not git('ls-files','-u','-z'), 'unmerged index')
    entries = {}
    if base:
        # Compare directly against the common tree. The index determines membership only.
        for row in paths(git('ls-tree','-rz',base)):
            prefix, path = row.split('\t',1)
            mode, _, oid = prefix.split()
            entries[path] = (mode,oid)
    elif not status_only:
        yield from changes('index', '--cached', '--ita-visible-in-index', head)
    current = set()
    for row in paths(git('ls-files','-t','--stage','-z')):
        tag, row = row.split(' ',1)
        prefix, path = row.split('\t',1)
        require(tag != 'S', 'skip-worktree entry requires separate review: '+path)
        mode, oid, stage = prefix.split()
        require(stage == '0', 'unmerged index')
        require(mode != '160000', 'worktree submodule requires separate review: '+path)
        current.add(path)
        entries.setdefault(path, ('000000','') if base else (mode,oid))
    if not status_only:
        for path in untracked_paths():
            require(not path.endswith('/'), 'untracked directory requires separate review: '+path)
            current.add(path)
            entries.setdefault(path, ('000000',''))
    algo = git('rev-parse','--show-object-format').decode().strip() if head is None else (
        'sha256' if len(head)==64 else 'sha1')
    for path, (mode, oid) in sorted(entries.items()):
        if path not in current:
            yield from describe('net','D',path,path,[mode,oid],['000000','0'*len(head)],content(mode,oid),b'')
            continue
        p = Path(path)
        require(not any(d.is_symlink() for d in p.parents), 'symlink parent: '+path)
        require(mode != '160000', 'worktree submodule requires separate review: '+path)
        if p.is_symlink():
            new, data = '120000', os.fsencode(os.readlink(p))
        elif p.is_file():
            new = '100755' if p.stat().st_mode & stat.S_IXUSR else '100644'
            data = p.read_bytes()
        else:
            if base and mode=='000000' and (not p.exists() or p.is_dir()):
                continue  # Added to the index, then removed again in the working tree.
            require(mode != '000000' and (not p.exists() or p.is_dir()), 'unsupported entry: '+path)
            new, data = '000000', b''
        actual = hashlib.new(algo, b'blob %d\0'%len(data)+data).hexdigest()
        if base:
            if mode=='000000':
                oid = '0'*len(head)
            if new=='000000':
                actual = '0'*len(head)
        if (mode,oid) == (new,actual):
            continue
        if status_only:
            yield path
            continue
        status = 'A' if mode=='000000' else 'D' if new=='000000' else 'M'
        yield from describe('net' if base else 'worktree',status,path,path,[mode,oid],[new,actual],content(mode,oid),data)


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
    names = {project_path(name) for name in args.candidate_spec}
    external = {str(Path(k).absolute().relative_to(Path.cwd())) for k in spec}
    require(names.isdisjoint(external),'ambiguous specification source')
    candidate_spec = {}
    if names:
        if args.worktree:
            candidate_spec = {name:spec_digest(name) for name in names}
        else:
            candidate_spec = tree_hashes(head,lambda path:str(path) in names,sorted(names))
            require(candidate_spec.keys()==names,'missing candidate specification')
    info = dict(version=7, candidate_spec=candidate_spec, repo=os.getcwd(), head=head, tree=git('rev-parse',head+'^{tree}').decode().strip(),
                branch=os.fsdecode(git('rev-parse','--abbrev-ref','HEAD').rstrip()),
                spec=spec, target_ref=args.target, source_ref=args.source, requirements=sorted(args.requirement))
    scope = acceptance(args)
    if scope is not None:
        info['acceptance'] = scope
    if args.target:
        require(git('rev-parse','--is-shallow-repository').strip()==b'false','shallow history')
        if args.worktree:
            info.update(worktree=True, comparison='net')
        target = commit(args.target)
        bases = git('merge-base','--all',target,head).decode().split()
        require(len(bases)==1,'ambiguous merge base')
        info.update(base=bases[0],target=target)
        if args.source:
            source = target if args.source=='NEW' else commit(args.source)
            if args.source!='NEW':
                git('merge-base','--is-ancestor',source,head)
            info['source'] = source
    if getattr(args, 'bound', None) is not None:
        require(binding(info)==args.bound, 'scope changed, regenerate options')
    return info


def project_path(name):
    path = Path(name)
    require(path.parts and not path.is_absolute() and '..' not in path.parts,
            'expected project-relative path: '+name)
    return str(path)


def tree_hashes(ref, wanted, names=(), *, parents=()):
    hashes = {}
    for row in paths(git('ls-tree','-rtz',ref,'--',*names)):
        header, name = row.split('\t',1)
        mode, _, oid = header.split()
        path = Path(name)
        if mode in ('120000','160000') and path in parents:
            raise ValueError('link in rule directory: '+name)
        if wanted(path):
            require(mode in ('100644','100755'), 'expected regular file: '+name)
            hashes[name] = hashlib.sha256(content(mode,oid)).hexdigest()
    return hashes


def change_status(before, after):
    if before == after:
        return 'same' if before else None
    return 'added' if not before else 'removed' if not after else 'changed'


def project_rules(meta, items, extra):
    """Compare both branches to their common base, including deleted policies."""
    dirs = {Path('.')}
    for item in items:
        if 'path' in item:
            for name in (item['old'],item['path']):
                dirs.update(Path(name).parents)
    explicit = {project_path(name) for name in extra}

    def wanted(path):
        return (str(path) in explicit or
                (path.parent in dirs and (path.name == 'AGENTS.md' or path.match('AGENTS-*.md'))))

    base = meta.get('base',meta['head'])
    parents = dirs | {d for name in explicit for d in Path(name).parents}
    baseline = tree_hashes(base,wanted,parents=parents)
    target = baseline
    if meta.get('target',base)!=base:
        target = tree_hashes(meta['target'],wanted,parents=parents)
    if meta['target_ref'] and not meta.get('worktree'):
        candidate = tree_hashes(meta['head'],wanted,parents=parents)
    else:
        names = explicit | baseline.keys() | target.keys()
        for directory in dirs:
            require(not any(d.is_symlink() for d in (directory,*directory.parents)),
                    'symlink in rule directory: '+str(directory))
            try:
                names.update(str(p) for p in directory.iterdir() if wanted(p))
            except (FileNotFoundError,NotADirectoryError):
                continue
        candidate = {}
        for name in names:
            path = Path(name)
            require(not any(d.is_symlink() for d in path.parents),'symlink in rule path: '+name)
            try:
                path.lstat()
            except (FileNotFoundError,NotADirectoryError):
                continue
            candidate[name] = spec_digest(name)
    known = baseline.keys() | candidate.keys() | target.keys()
    require(explicit <= known,'missing project rules: '+str(sorted(explicit-known)))
    rules = {}
    for name in sorted(known):
        old, new, upstream = baseline.get(name),candidate.get(name),target.get(name)
        status, target_status = change_status(old,new),change_status(old,upstream)
        impact = status in ('changed','removed') or target_status in ('added','changed','removed')
        rules[name] = dict(sha256=new, baseline_sha256=old, target_sha256=upstream,
                           status=status, target_status=target_status, explicit=name in explicit,
                           required=impact or name in explicit or Path(name).name=='AGENTS.md',
                           needs_impact=impact)
    return rules


def classify_signals(items, requested):
    """Keep ambiguous JS/TS hints on their file until explicitly promoted."""
    require(len(set(requested))==len(requested), 'duplicate behavior')
    requested = set(requested)
    pending = requested.copy()
    files = {i['id']:i for i in items if 'path' in i}
    hints = defaultdict(list)
    retained = []
    for item in items:
        if item['kind']=='behavior':
            f = files[item['file']]
            key = item['signal']+'='+item['subject']
            if key not in requested and all(f[k].endswith(('.js','.ts')) for k in ('old','path')):
                hints[item['file']].append(item['signal'])
                continue
            pending.discard(key)
        retained.append(item)
    for value in sorted(pending):
        signal,_,subject = value.partition('=')
        retained.append(behavior(signal,subject))
    return retained,hints


def collect(args):
    meta = identity(args)
    items = []
    if args.target and not args.worktree:
        items.extend(changes('branch',meta['base'],meta['head']))
        if args.source:
            for line in git('rev-list','--parents',meta['source']+'..'+meta['head']).decode().splitlines():
                entry = dict(kind='history',commit=line.split()[0],parents=line.split()[1:])
                items.append(dict(entry,id=digest(entry)))
    if args.worktree:
        local = list(workspace(meta['head'],meta.get('base')))
        require(local == list(workspace(meta['head'],meta.get('base'))), 'workspace changed during collection')
        items.extend(local)
    items, hints = classify_signals(items,args.behavior)
    items.extend(requirement_items(meta))
    require(identity(args)==meta, 'candidate changed during collection')
    meta['hints'] = dict(hints)
    meta['rules'] = project_rules(meta,items,args.rule)
    result = dict(meta=meta,items=items)
    require(len(ids(result))==len(items),'duplicate inventory entry')
    return dict(result,candidate=digest(result))


def ids(scope):
    return {i['id'] for i in scope['items']}


def required_fields(row, keys, prefix=''):
    require(isinstance(row,dict),'expected object at '+(prefix.rstrip('.') or 'report'))
    for key in keys:
        require(key in row, f"missing field '{prefix}{key}'")


RECEIPT_FIELDS = ('ids','status','standards','specification','evidence')


def expand(scope, report):
    required_fields(report,('candidate',))
    if 'groups' in report:
        require(report['candidate']==scope['candidate'], 'stale numbered draft')
        require(set(report)<={'candidate','groups','behaviors','blockers','rules','excluded_hints'},
                'mixed report formats')
        report = report.copy()
        assignments, receipts = [], []
        groups = report.pop('groups')
        require(isinstance(groups,list), 'expected numbered groups')
        for n,row in enumerate(groups):
            required_fields(row,('unit',*RECEIPT_FIELDS),f'groups[{n}].')
            numbers = row['ids']
            require(isinstance(numbers,list) and numbers and all(
                type(n) is int and 1<=n<=len(scope['items']) for n in numbers), 'invalid item number')
            keys = [scope['items'][n-1]['id'] for n in numbers]
            assignments.append(dict(unit=row['unit'],ids=keys))
            receipts.append(dict(row,candidate=scope['candidate'],ids=keys))
        return dict(report,assignments=assignments,receipts=receipts)

    if 'single' not in report:
        return report
    require(set(report)<={'candidate','single','behaviors','blockers','rules','excluded_hints'}, 'mixed report formats')
    row = report['single']
    required_fields(row,RECEIPT_FIELDS,'single.')
    require('candidate' not in row and 'unit' not in row, 'unexpected single receipt identity')
    return dict({k:report[k] for k in ('behaviors','blockers','rules','excluded_hints') if k in report},
                candidate=report['candidate'], assignments=[dict(unit='main',ids=row['ids'])],
                receipts=[dict(row,unit='main',candidate=report['candidate'])])


def field(row, key, prefix=''):
    required_fields(row,(key,),prefix)
    value = row[key]
    require(isinstance(value,str) and value.strip(), f"expected non-empty field '{prefix}{key}'")
    return value


def check_behaviors(scope, report):
    expected = {i['id']:i for i in scope['items'] if i['kind']=='behavior'}
    rows = report.get('behaviors',{})
    require(isinstance(rows,dict) and rows.keys() <= expected.keys(), 'unknown behavior')
    unverified = []
    for key,row in rows.items():
        require(isinstance(row,dict), 'invalid behavior receipt')
        prefix = f'behaviors.{key}.'
        status = field(row,'status',prefix)
        if status in ('na','unverified'):
            field(row,'reason',prefix)
            if status=='unverified':
                unverified.append(key)
            continue
        require(status in ('static','reproduced'), 'invalid behavior status')
        field(row,'evidence',prefix)
        if status=='reproduced':
            field(row,'command',prefix)
        for check in expected[key]['checks']:
            field(row,check,prefix)
    return sorted(expected.keys()-rows.keys()), sorted(unverified)


def check_blockers(scope, report):
    # Absence is a gap, including in a reuse draft. [] is an explicit decision.
    if 'blockers' not in report:
        return None
    rows = report['blockers']
    require(isinstance(rows,list), 'expected blockers list')
    base = scope['meta'].get('base',scope['meta']['head'])
    wanted = ids(scope)
    requirements = {i['id'] for i in scope['items'] if i['kind']=='requirement'}
    for n,row in enumerate(rows):
        prefix = f'blockers[{n}].'
        require(field(row,'item',prefix) in wanted, 'unknown blocker item')
        require(field(row,'base',prefix)==base, 'wrong blocker baseline')
        for key in ('case','baseline','current','impact','counterevidence'):
            field(row,key,prefix)
        attribution = field(row,'attribution',prefix)
        require(attribution in ('new','expanded','existing'), 'invalid blocker attribution')
        if attribution=='existing':
            require(field(row,'requirement',prefix) in requirements, 'existing blocker needs active requirement ID')
    return len(rows)


def check_rules(scope, report):
    expected = scope['meta']['rules']
    rows = report.get('rules', {})
    require(isinstance(rows,dict) and rows.keys() <= expected.keys(), 'unknown project rule')
    missing = []
    for name, rule in expected.items():
        row = rows.get(name, {})
        require(isinstance(row,dict), 'invalid rule receipt: '+name)
        if isinstance(row.get('reason'),str) and row['reason'].strip():
            if row.get('status') == 'na' and not rule['required']:
                continue
            if rule['needs_impact'] and not (
                    isinstance(row.get('impact'),str) and row['impact'].strip()
                    and all(k in row and row[k]==rule[k] for k in ('baseline_sha256','target_sha256'))):
                missing.append(name)
                continue
            if (row.get('status') == 'full' and 'sha256' in row and row['sha256'] == rule['sha256']
                    and isinstance(row.get('evidence'),str) and row['evidence'].strip()):
                continue
        missing.append(name)
    return missing


def evidence_gaps(scope, report):
    """Grouping by unit alone allows a blanket receipt to be split and copied."""
    files = {i['id']:Path(i['path']).parent for i in scope['items'] if 'path' in i}
    items = {i['id']:i for i in scope['items']}
    def normalized(text):
        return ' '.join(text.split())
    def justified(row):
        shared = row.get('shared')
        return isinstance(shared,dict) and all(isinstance(shared.get(k),str) and shared[k].strip()
                                               for k in ('reason','locator'))
    groups = defaultdict(list)
    directories = defaultdict(set)
    for row in report['receipts']:
        key = normalized(row['evidence'])
        for item_id in row['ids']:
            file_id = items[item_id].get('file',item_id)
            if file_id in files:
                directories[key].add(files[file_id])
                groups[key].append((item_id,row))
    gaps = {item_id for key, entries in groups.items() if len(directories[key])>1
            for item_id,row in entries if not justified(row)}

    observations = defaultdict(list)
    for item_id,row in report.get('behaviors',{}).items():
        if row['status'] not in ('static','reproduced'):
            continue
        item = items[item_id]
        signature = (item['signal'], normalized(row['evidence']),
                     tuple(normalized(row[k]) for k in item['checks']))
        observations[signature].append((item_id,row))
    for entries in observations.values():
        if len(entries)>1:
            gaps.update(item_id for item_id,row in entries if not justified(row))
    return sorted(gaps)


def verify(scope, report):
    original = report
    report = expand(scope, report)
    form = 'groups' if 'groups' in original else 'single' if 'single' in original else 'receipts'
    require(report['candidate']==scope['candidate'], 'stale candidate')
    wanted = ids(scope)
    assigned = {}
    required_fields(report,('assignments','receipts'))
    require(isinstance(report['assignments'],list) and isinstance(report['receipts'],list),
            'expected assignments and receipts lists')
    for n,row in enumerate(report['assignments']):
        required_fields(row,('ids','unit'),f'assignments[{n}].')
        for key in row['ids']:
            require(key in wanted and key not in assigned,'invalid or duplicate assignment')
            assigned[key] = field(row,'unit',f'assignments[{n}].')
    done = set()
    for n,row in enumerate(report['receipts']):
        prefix = 'single.' if form=='single' else f'{form}[{n}].'
        required_fields(row,('candidate','unit',*RECEIPT_FIELDS),prefix)
        require(row['candidate']==scope['candidate'], 'stale receipt')
        for key in ('unit','standards','specification','evidence'):
            field(row,key,prefix)
        require(row['status'] in ('reviewed','alternative'), 'incomplete receipt')
        if row['status']=='alternative':
            field(row,'reason',prefix)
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
    hints = scope['meta']['hints']
    excluded = report.get('excluded_hints',{})
    require(isinstance(excluded,dict) and excluded.keys() <= hints.keys(), 'unknown hint file')
    pending = sorted(k for k in hints if not isinstance(excluded.get(k),str) or not excluded[k].strip())
    result.update(missing_hints=pending, records_complete=result['records_complete'] and not pending)
    missing_rules = check_rules(scope,report)
    result.update(missing_rules=missing_rules,
                  records_complete=result['records_complete'] and not missing_rules)
    gaps, unverified = check_behaviors(scope,report)
    duplicates = evidence_gaps(scope,report)
    result.update(evidence_gaps=duplicates,
                  records_complete=result['records_complete'] and not duplicates)
    blockers = check_blockers(scope,report)
    result.update(missing_behaviors=gaps, unverified=unverified, blocker_count=blockers,
                  records_complete=result['records_complete'] and not gaps and not unverified and blockers is not None)
    return result


def target_paths(start, end):
    if start == end:
        return set()
    return set(paths(git('diff','--name-only','--no-renames','--no-ext-diff','--no-textconv',
                         '--ignore-submodules=none','-z',start,end,'--')))


def overlap(scope, changed):
    return {i[k] for i in scope['items'] if 'path' in i for k in ('old','path') if i[k] in changed}


def target_impact(scope, remote_tip):
    meta = scope['meta']
    changed = target_paths(meta['base'],meta['target'])
    freshness = 'unverified'
    if remote_tip is not None:
        require(len(remote_tip)==len(meta['target']) and re.fullmatch('[0-9a-f]+',remote_tip),
                'expected a full remote target commit ID')
        freshness = 'match' if remote_tip==meta['target'] else 'mismatch'
    return dict(paths=sorted(changed),overlap=sorted(overlap(scope,changed)),freshness=freshness)


def inventory_delta(scope, previous):
    require(previous['candidate']==digest(dict(meta=previous['meta'],items=previous['items'])), 'invalid prior inventory')
    old, new = previous['meta'],scope['meta']
    require(old['repo']==new['repo'] and bool(old['target_ref'])==bool(new['target_ref']), 'different review scope')
    changed = sorted(k for k in set(old)|set(new) if old.get(k)!=new.get(k))
    result = dict(candidate=scope['candidate'], changed_fields=changed,
                  added=sorted(ids(scope)-ids(previous)), removed=sorted(ids(previous)-ids(scope)),
                  unchanged_ids=sorted(ids(previous)&ids(scope)))
    if 'acceptance' in old or 'acceptance' in new:
        before, after = (m.get('acceptance',{}).get('mapping',{}) for m in (old,new))
        result['acceptance_changes'] = {k:dict(before=before.get(k),after=after.get(k))
                                        for k in sorted(before.keys()|after.keys()) if before.get(k)!=after.get(k)}
        result['removed_requirements'] = sorted(set(old['requirements'])-set(new['requirements']))
    require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['head']) and commit(old['head'])==old['head'],
            'expected a full previous commit ID')
    if old.get('target') != new.get('target'):
        require(re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',old['target']) and commit(old['target'])==old['target'],
                'expected a full previous target ID')
        result['target_overlap'] = sorted(overlap(scope,target_paths(old['target'],new['target'])))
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


def rule_impact(previous, scope, missing):
    """Only implicitly discovered subtree rules have a known local boundary."""
    old, new = (s['meta']['rules'] for s in (previous,scope))
    changed = {k for k in old.keys() | new.keys() if old.get(k)!=new.get(k)}
    if missing or any(Path(k).parent == Path('.') or any(
            rules.get(k,{}).get('explicit') for rules in (old,new)) for k in changed):
        return ids(previous)
    if not changed:
        return set()
    roots = {Path(k).parent for k in changed}
    affected = {i['id'] for i in previous['items'] if 'path' in i
                and any(roots.intersection(Path(i[k]).parents) for k in ('old','path'))}
    return affected | {i['id'] for i in previous['items'] if 'path' not in i
                       and ('file' not in i or i['file'] in affected)}


def committed_matches(previous, scope, available):
    """Carry a net review to a commit only for byte-identical files and exact block ranges."""
    if previous['meta'].get('comparison')!='net' or scope['meta'].get('worktree'):
        return {}
    files = {}
    blocks = {}
    for item in previous['items']:
        if item.get('layer')=='net':
            files[item['path']] = item
        elif item['kind']=='block':
            blocks[(item['file'],*item['old_range'],*item['new_range'])] = item['id']
    pairs = {}
    for item in scope['items']:
        if item.get('layer')=='branch':
            old = files.get(item['path'])
            if old and all(old[k]==item[k] for k in ('old','before','after','kind','status')):
                pairs[item['id']] = old['id']
        elif item['kind']=='block' and item['file'] in pairs:
            key = (pairs[item['file']],*item['old_range'],*item['new_range'])
            if key in blocks:
                pairs[item['id']] = blocks[key]
    return {k:v for k,v in pairs.items() if v in available}


def reuse(scope, request):
    """Suggest evidence matches. Never infer unchanged intent or issue approvals."""
    previous = request['previous']
    report = expand(previous, request['report'])
    diff = inventory_delta(scope,previous)
    require(previous['meta']['version']==scope['meta']['version'], 'recollect after schema change')
    require(len(previous['items'])==len(ids(previous)), 'duplicate previous ID')
    checked = verify(previous,report)
    available = ids(previous)-set(checked['missing'])-set(checked['evidence_gaps'])
    available -= rule_impact(previous,scope,checked['missing_rules'])
    pending = set(checked['missing_hints'])
    available -= pending | {i['id'] for i in previous['items'] if i.get('file') in pending}
    # Behavior observations and baseline comparisons require a fresh decision.
    available -= {i['id'] for i in previous['items'] if i['kind']=='behavior'}
    # Scope changes can preserve code evidence, never a batch acceptance verdict.
    if 'acceptance' in diff['changed_fields']:
        available -= {i['id'] for i in previous['items'] if i['kind']=='requirement'}
    matches = {k:k for k in diff['unchanged_ids'] if k in available}
    matches.update(committed_matches(previous,scope,available))
    old = unique_blocks(previous)
    for sig,key in unique_blocks(scope).items():
        if old.get(sig) in available and key not in matches:
            matches[key] = old[sig]
    # Same-path changes on the target require new integration evidence, even for identical IDs.
    touched = set(diff.get('target_overlap',[]))
    affected = {i['id'] for i in scope['items'] if 'path' in i and touched.intersection((i['old'],i['path']))}
    for item in scope['items']:
        if item['id'] in affected or item.get('file') in affected:
            matches.pop(item['id'],None)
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
            if 'shared' in row:
                receipt['shared'] = row['shared']
            if row['status']=='alternative':
                receipt['reason'] = row['reason']
            receipt.update(candidate=scope['candidate'],ids=current,
                           origin=dict(candidate=previous['candidate'],ids=keys,reason=reason))
            draft['receipts'].append(receipt)
    return dict(candidate=scope['candidate'],changed_fields=diff['changed_fields'],
                needs_confirmation={k:v for k,v in matches.items() if k not in reasons},
                needs_review=sorted(ids(scope)-set(matches)),removed=diff['removed'],
                draft=draft, missing_rules=list(scope['meta']['rules']), missing=verify(scope,draft)['missing'])


def merge_attributes(meta):
    # The temporary bare index cannot reproduce versioned merge attributes.
    seen = set()
    for ref in ('base','head','target'):
        for row in paths(git('ls-tree','-rz',meta[ref])):
            header,name = row.split('\t',1)
            if Path(name).name != '.gitattributes':
                continue
            mode,_,oid = header.split()
            if mode not in ('100644','100755'):
                return True
            if oid not in seen:
                seen.add(oid)
                # Git's built-in binary macro expands to -diff -merge -text.
                if any(b'merge' in line.lower() or b'filter' in line.lower()
                       or b'binary' in line.split()[1:]
                       for line in content(mode,oid).splitlines() if not line.lstrip().startswith(b'#')):
                    return True
    return False


def compatibility(meta):
    """Use a disposable bare object store. Never run repository merge drivers."""
    pair = {k:meta[k] for k in ('base','head','target')}
    def unknown(reason):
        return dict(pair,status='unverified',reason=reason)
    if meta['base'] in (meta['head'],meta['target']):
        return dict(pair,status='clean',paths=[])
    try:
        config = git('config','--name-only','--list').lower().splitlines()
        if any(k.startswith((b'merge.',b'filter.')) for k in config):
            return unknown('custom merge or filter settings require project verification')
        if b'core.attributesfile' in config or merge_attributes(meta):
            return unknown('merge attributes require project verification')
        def git_path(name):
            return Path(os.fsdecode(git('rev-parse','--git-path',name).rstrip(b'\n'))).resolve()
        if git_path('info/attributes').exists():
            return unknown('local attributes require project verification')
        objects = git_path('objects')
        if '\n' in str(objects) or '\r' in str(objects):
            return unknown('unsupported object path')
        parent = Path(os.environ.get('TMPDIR') or '/tmp').resolve()
        if parent.is_relative_to(Path.cwd()) or parent.is_relative_to(objects.parent):
            return unknown('temporary directory must be outside project and Git metadata')
        algo = git('rev-parse','--show-object-format').decode().strip()
        with tempfile.TemporaryDirectory(dir=parent,prefix='delivery-merge-') as temp:
            env.local_git(temp,'init','--bare','--template=','--object-format='+algo)
            (Path(temp)/'objects/info/alternates').write_bytes(os.fsencode(objects)+b'\n')
            result = subprocess.run([env.GIT,'--no-replace-objects','merge-tree','--write-tree',
                                     '--name-only','--no-messages','-z',meta['target'],meta['head']],
                                    cwd=temp,env=dict(env.ENV,GIT_ATTR_NOSYSTEM='1'),
                                    capture_output=True,timeout=60)
            if result.returncode not in (0,1):
                return unknown('isolated merge-tree unavailable or missing objects')
            fields = paths(result.stdout)
            if not fields or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',fields[0]):
                return unknown('unexpected merge-tree output')
            return dict(pair,status='conflict' if result.returncode else 'clean',paths=fields[1:])
    except (OSError,subprocess.SubprocessError):
        return unknown('isolated Git check failed or timed out')


COMPAT_EXIT = {'clean':0,'conflict':1,'unverified':2}


def checked_compatibility(args, meta):
    result = compatibility(meta)
    current = identity(args)
    require(all(meta[k]==v for k,v in current.items()), 'candidate changed during compatibility check')
    return result


def prepare(scope):
    """Short working index. Numbering is local to this exact candidate."""
    meta = scope['meta']
    index = []
    for number,item in enumerate(scope['items'],1):
        if item['kind']=='block':
            index.append([number,'block',item['old_range'],item['new_range']])
        elif 'path' in item:
            index.append([number,item['layer'],item['status'],item['path']]+
                         ([item['old']] if item['old']!=item['path'] else []))
        elif item['kind']=='behavior':
            index.append([number,item['kind'],item['signal'],item['subject'],item['id']])
        elif item['kind']=='requirement':
            index.append([number,item['kind'],item['name'],item.get('role')])
        else:
            index.append([number,'history',item['commit']])
    return dict(candidate=scope['candidate'],index=index,
                counts=Counter(i['kind'] for i in scope['items']),
                basis={k:meta[k] for k in ('branch','head','base','target','source','worktree','acceptance') if k in meta},
                rules={k:v['required'] for k,v in meta['rules'].items()},
                rule_changes={k:[v['status'],v['target_status']] for k,v in meta['rules'].items()
                              if v['needs_impact'] or v['status']=='added'},
                specs=dict(candidate=meta['candidate_spec'],external=meta['spec']),
                hints={i['path']+'@'+i['layer']:dict(file=i['id'],signals=meta['hints'][i['id']])
                       for i in scope['items'] if i['id'] in meta['hints']})


def draft(scope):
    """Leave all professional judgments and the blocker declaration unset."""
    groups, observations = {}, {}
    for number,item in enumerate(scope['items'],1):
        owner = item.get('file',item['id'])
        if owner not in groups:
            groups[owner] = dict(unit='u'+str(number),ids=[],status='pending',
                                 standards='',specification='',evidence='')
        groups[owner]['ids'].append(number)
        if item['kind']=='behavior':
            observations[item['id']] = dict.fromkeys(item['checks'],'')
            observations[item['id']].update(status='pending', evidence='')
    result = dict(candidate=scope['candidate'],groups=list(groups.values()))
    if observations:
        result['behaviors'] = observations
    if scope['meta']['hints']:
        result['excluded_hints'] = dict.fromkeys(scope['meta']['hints'],'')
    if scope['meta']['rules']:
        result['rules'] = {k:dict(sha256=v['sha256'],status='pending',reason='',evidence='')
                           for k,v in scope['meta']['rules'].items()}
        for name,rule in scope['meta']['rules'].items():
            if rule['needs_impact']:
                result['rules'][name].update(baseline_sha256=rule['baseline_sha256'],
                                             target_sha256=rule['target_sha256'],impact='')
    return result


def summary(scope, report):
    checked = verify(scope,report)
    missing = set(checked['missing'])
    coverage = defaultdict(lambda:dict(total=0,recorded=0))
    for item in scope['items']:
        counts = coverage[item['kind']]
        counts['total'] += 1
        counts['recorded'] += int(item['id'] not in missing)
    result = {k:len(v) if isinstance(v,list) else v for k,v in checked.items()}
    result.update(candidate=scope['candidate'],coverage=coverage,
                  behavior_status=Counter(row['status'] for row in report.get('behaviors',{}).values()))
    return result


def clean_checkout(head):
    # No global filters or external diff drivers. Fail closed on ambiguous state.
    flags = ('--no-ext-diff', '--no-textconv', '--name-only', '-z')
    return (not git('diff', '--cached', *flags, head, '--')
            and not git('diff', *flags, '--') and not untracked_paths()
            and commit('HEAD') == head)


def validation(scope, request):
    """Classify reported results, never grant coverage or approval."""
    previous = request['previous']
    diff = inventory_delta(scope, previous)
    changes = set(diff['added'] + diff['removed'])
    files = {item[key] for inventory in (scope, previous) for item in inventory['items']
             if item['id'] in changes and 'path' in item for key in ('old', 'path') if key in item}
    require(previous.get('kit_snapshot') == snapshot(), 'validation tool version changed')
    require(isinstance(request['checks'], list) and request['checks'], 'missing validation checks')
    same = scope['candidate'] == previous['candidate']
    stable = not set(diff['changed_fields']).difference({'hints'}) and bool(files)
    results = []
    for check in request['checks']:
        require(check['candidate'] == previous['candidate'], 'wrong validation candidate')
        status = check['result']
        require(status in ('passed', 'failed', 'blocked', 'skipped', 'not_run'), 'invalid validation result')
        field(check, 'command')
        field(check, 'evidence')
        prefixes = check.get('paths', [])
        require(isinstance(prefixes, list) and all(isinstance(x, str) and x.strip() and
                not x.startswith('/') and '..' not in x.split('/') and str(Path(x)) == x
                and x != '.' and not set('*?[]').intersection(x) for x in prefixes), 'invalid coverage paths')
        if status == 'passed':
            affected = any(f == x or f.startswith(x+'/') for x in prefixes for f in files)
            status = ('current' if same else 'prior_paths_unchanged'
                      if stable and prefixes and not affected else 'needs_rerun')
        results.append(dict(check, classification=status))
    return dict(candidate=scope['candidate'], checks=results)


def merge_target(name, head):
    ref = 'refs/heads/'+name
    git('check-ref-format', ref)
    tip = commit(ref)
    occupied = git('for-each-ref','--format=%(refname)%00%(worktreepath)%00',ref)
    worktree = occupied.split(b'\0', 2)[1]
    ahead, behind = map(int, git('rev-list','--left-right','--count',head+'...'+tip).split())
    require(commit(ref)==tip and commit('HEAD')==head, 'branch moved during inspection')
    return dict(branch=name, tip=tip, worktree=os.fsdecode(worktree) or None,
                ahead=ahead, behind=behind)


def project(root_only, target=None):
    root = os.fsdecode(git('rev-parse', '--show-toplevel').removesuffix(b'\n'))
    if root_only:
        print(root)
        return
    os.chdir(root)  # Only this child process changes directories.
    try:
        head = git('rev-parse', '--verify', '--quiet', 'HEAD^{commit}').decode().strip()
    except subprocess.CalledProcessError as error:
        if error.returncode != 1:
            raise
        head = None  # A newly initialized branch has no commit yet.
    try:
        branch = os.fsdecode(git('symbolic-ref', '-q', '--short', 'HEAD').removesuffix(b'\n'))
    except subprocess.CalledProcessError as error:
        if error.returncode != 1 or not head:
            raise
        branch = None

    if target is not None:
        require(head and target.strip(), 'merge inspection requires HEAD and target')
        print(json.dumps(dict(root=root, branch=branch, head=head, target=merge_target(target, head))))
        return

    def cached(flag):
        return set(paths(git('diff', '--cached', '--no-renames', '--no-ext-diff', '--no-textconv',
                             flag, '--name-only', '-z', '--')))

    staged = cached('--ita-invisible-in-index')
    # An empty intent-to-add file has the same blob as its index placeholder.
    intent = cached('--ita-visible-in-index') - staged
    untracked = untracked_paths()
    modified = intent.union(workspace(head, status_only=True))
    print(json.dumps(dict(root=root, kit=str(env.ROOT), branch=branch, head=head,
                          staged=sorted(staged), unstaged=sorted(modified), untracked=sorted(untracked))))


def index_delta(base):
    require(not git('ls-files', '-u', '-z'), 'unmerged index')
    raw = iter(paths(git('diff', '--cached', '--raw', '--no-abbrev', '--no-renames',
                         '--no-ext-diff', '--no-textconv', '--ignore-submodules=none',
                         '--ita-invisible-in-index', '-z', base, '--')))
    result = {}
    for header in raw:
        _, mode, _, oid, status = header[1:].split()
        require(status in 'ADMT', 'unsupported index entry')
        result[next(raw)] = [mode, oid]
    return result


def staged(previous):
    """Compare the proposed tree to a frozen net review, never to today's working files."""
    meta, items = previous['meta'], previous['items']
    require(previous['candidate'] == digest(dict(meta=meta, items=items)), 'invalid review inventory')
    require(meta['version']==7 and meta.get('comparison')=='net' and meta.get('worktree'),
            'provide collect --target REF --worktree inventory')
    require(meta['repo']==os.getcwd(), 'different repository')
    expected = {item['path']:item['after'] for item in items if 'path' in item}
    def checked_index():
        require(commit('HEAD')==meta['head'] and commit(meta['target_ref'])==meta['target']
                and os.fsdecode(git('rev-parse','--abbrev-ref','HEAD').rstrip())==meta['branch'],
                'review branch, HEAD or target changed')
        require(git('merge-base','--all',meta['target'],meta['head']).decode().split()==[meta['base']],
                'review base changed')
        return index_delta(meta['base'])
    actual = checked_index()
    require(actual == checked_index(), 'index changed during comparison')
    extra = sorted(actual.keys()-expected.keys())
    missing = sorted(expected.keys()-actual.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if expected[k]!=actual[k])
    return dict(candidate=previous['candidate'], matches=actual==expected,
                extra=extra, missing=missing, changed=changed)


def scope_parser():
    p = argparse.ArgumentParser(add_help=False, allow_abbrev=False)

    p.add_argument('--target', help='review changes from merge base to HEAD')
    p.add_argument('--worktree',action='store_true',help='include local changes, alone or with --target')
    p.add_argument('--source', help='old remote source ref, or NEW for a confirmed new branch')
    p.add_argument('--behavior',action='append',default=[],metavar='SIGNAL=subject')
    p.add_argument('--rule',action='append',default=[],metavar='PATH',
                   help='additional applicable rule in the candidate; repeat for each file')
    p.add_argument('--spec',action='append',default=[],help='independent specification from disk')
    p.add_argument('--candidate-spec',action='append',default=[],help='specification from reviewed candidate')
    p.add_argument('--requirement',action='append',default=[])
    mode = p.add_mutually_exclusive_group()
    mode.add_argument('--batch',metavar='ID',action='append')
    mode.add_argument('--all',action='store_true',help='final acceptance of every supplied requirement')
    for flag in ('due','stage','later','prior','constraint','check'):
        p.add_argument('--'+flag,action='append',default=[],
                       metavar='ID=detail' if flag in ('stage','later','prior') else 'ID')
    return p


def binding(meta):
    # HEAD can advance between reviews. Each new candidate still needs its own evidence.
    return {k:v for k,v in meta.items() if k not in ('head','tree')}


def main():
    options = scope_parser()
    p = argparse.ArgumentParser(parents=[options], allow_abbrev=False)
    p.add_argument('action', choices=['project','staged','options','collect','verify','delta','reuse',
                                      'compat','prepare','draft','summary','validation','rules'])
    p.add_argument('--merge-target')
    p.add_argument('--root-only', action='store_true')
    p.add_argument('--options', help='JSON returned by options, instead of individual scope flags')
    p.add_argument('--compat',action='store_true',help='opt in to isolated branch check during prepare')
    p.add_argument('--remote-tip',help='observed target commit for prepare, no network access')
    args = p.parse_args()
    # local_git deliberately strips ambient Git settings. Never report a match
    # for the default repository/index when the caller selected another one.
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE'):
        require(key not in os.environ, 'unsupported Git override: '+key)
    defaults = vars(options.parse_args([]))
    explicit = any(getattr(args,k)!=v for k,v in defaults.items())
    require(not args.root_only or args.action=='project', '--root-only requires project')
    require(args.merge_target is None or (args.action=='project' and not args.root_only), 'use project --merge-target')
    if args.action in ('project','staged'):
        require(not explicit and args.options is None and not args.compat and args.remote_tip is None,
                'unexpected scope flags')
        if args.action=='project':
            return project(args.root_only, args.merge_target)
        version = snapshot()
        result = staged(json.load(sys.stdin,object_pairs_hook=unique))
        require(version==snapshot(), 'kit changed during staging check')
        result['kit_snapshot'] = version
        print(json.dumps(result))
        return 0 if result['matches'] else 1
    if args.options is not None:
        require(args.action!='options' and not explicit,
                'do not mix --options with individual scope flags')
        saved = json.loads(args.options, object_pairs_hook=unique)
        params = saved['params']
        require(saved['checksum']==digest([params,saved['binding']]), 'invalid options checksum')
        require(isinstance(params,list) and all(isinstance(v,str) for v in params), 'invalid parameters')
        vars(args).update(vars(options.parse_args(params)))
    if args.action=='options':
        params = []
        for k, default in defaults.items():
            value = getattr(args,k)
            if value!=default:
                flag = '--'+k.replace('_','-')
                if value is True:
                    params.append(flag)
                else:
                    params.extend(flag+'='+v for v in (value if isinstance(value,list) else [value]))
    if args.batch is not None:
        require(len(args.batch)==1, 'choose a single batch')
        args.batch = args.batch[0]
    require(args.source is None or args.source.strip(), 'empty source')
    require(all(name.strip() for name in args.requirement), 'empty requirement')
    require(not args.source or args.target, 'source requires target')
    require(args.worktree or args.target, 'provide --target or --worktree')
    require(args.target is None or args.target.strip(), 'missing target')
    require(not args.worktree or not args.source, 'push history requires a committed candidate')
    require(not args.compat or (args.action=='prepare' and args.target), '--compat requires prepare --target')
    require(args.remote_tip is None or (args.action=='prepare' and args.target), '--remote-tip requires prepare --target')
    if args.action=='options':
        bound = binding(identity(args))
        print(json.dumps(dict(params=params, binding=bound, checksum=digest([params,bound])),separators=(',',':')))
        return
    if args.options is not None:
        require(isinstance(saved['binding'], dict), 'invalid options binding')
        args.bound = saved['binding']
    if args.action=='compat':
        require(args.target and not args.worktree,'compat checks committed branches only')
        result = checked_compatibility(args,identity(args))
        print(json.dumps(result))
        return COMPAT_EXIT[result['status']]
    version = snapshot() if args.action in ('collect','prepare','summary','verify','validation','rules') else None
    scope = collect(args)
    if args.action=='prepare':
        result = prepare(scope)
        if args.target:
            result['target_impact'] = target_impact(scope,args.remote_tip)
        if args.compat:
            result['compatibility'] = checked_compatibility(args,scope['meta'])
    elif args.action=='rules':
        meta = scope['meta']
        result = dict(rules=meta['rules'],baseline=meta.get('base',meta['head']),
                      target=meta.get('target'),source='worktree' if args.worktree else meta['head'])
    elif args.action=='draft':
        result = draft(scope)
    elif args.action=='collect':
        result = scope
        if not args.worktree:
            result['clean_checkout'] = clean_checkout(scope['meta']['head'])
    elif args.action=='validation':
        request = json.load(sys.stdin, object_pairs_hook=unique)
        if not args.worktree:
            require(request['previous'].get('clean_checkout') is True and clean_checkout(scope['meta']['head']),
                    'commit validation requires clean snapshots before and after, use --worktree')
        result = validation(scope, request)
    else:
        result = {'verify':verify,'delta':delta,'reuse':reuse,'summary':summary}[args.action](
            scope,json.load(sys.stdin,object_pairs_hook=unique))
    if version:
        require(version==snapshot(), 'kit changed during review')
        result.update(kit_snapshot=version,candidate=scope['candidate'])
    print(json.dumps(result,separators=(',',':')) if args.action in ('summary','prepare','draft') else json.dumps(result))
    if args.compat:
        return COMPAT_EXIT[result['compatibility']['status']]
    if args.action=='summary' and result['blocker_count']:
        return 1
    return 0 if result.get('records_complete',True) else 1


if __name__=='__main__':
    try:
        sys.exit(main())
    except KeyError as error:
        sys.exit(f"review scope unavailable: missing field {error}")
    except (ValueError, OSError, TypeError, RuntimeError, subprocess.CalledProcessError) as error:
        sys.exit('review scope unavailable: '+str(error))
