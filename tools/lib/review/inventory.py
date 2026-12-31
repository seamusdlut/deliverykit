from collections import defaultdict
import hashlib
import os
import re
from pathlib import Path
import stat
import subprocess

import environment as env
from lib.validation import require, digest
from lib.git_ops import git, commit, paths
from lib.diff import lines, ranges


def content(mode, oid):
    if mode in ('000000', '160000'):
        return b''
    return git('cat-file', 'blob', oid)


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


def binding(meta):
    # HEAD can advance between reviews. Each new candidate still needs its own evidence.
    return {k:v for k,v in meta.items() if k not in ('head','tree')}
