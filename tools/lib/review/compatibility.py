import hashlib
import os
import re
import signal
from pathlib import Path
import subprocess
import tempfile
import sys

import environment as env
from lib.validation import require
from lib.review.merge_checks import minimum, report, compare, validate_plan
from lib.git_ops import git, paths
from lib.review.inventory import content, identity


REGULAR = ('100644', '100755')


def merge_attributes(meta):
    # The temporary bare index cannot reproduce versioned merge attributes.
    seen = set()
    for ref in ('base','head','target'):
        for row in paths(git('ls-tree','-rz',meta[ref])):
            header,name = row.split('\t',1)
            if Path(name).name != '.gitattributes':
                continue
            mode,_,oid = header.split()
            if mode not in REGULAR:
                return True
            if oid not in seen:
                seen.add(oid)
                # Git's built-in binary macro expands to -diff -merge -text.
                if any(b'merge' in line.lower() or b'filter' in line.lower()
                       or b'binary' in line.split()[1:]
                       for line in content(mode,oid).splitlines() if not line.lstrip().startswith(b'#')):
                    return True
    return False


def unsupported_entry(store, rows):
    files, links = set(), []
    for row in rows:
        header, name = row.split('\t', 1)
        mode, _, oid = header.split()
        if mode in REGULAR:
            files.add(name)
        elif mode == '120000':
            links.append((name, oid))
        elif mode == '160000':
            return 'submodule requires project verification: ' + name
        else:
            return 'unsupported tree entry: ' + name
    if not links:
        return None
    # Only directories with tracked descendants exist after checkout-index.
    directories = set()
    for path in files.union(name for name, _ in links):
        parent = path.rpartition('/')[0]
        while parent and parent not in directories:
            directories.add(parent)
            parent = parent.rpartition('/')[0]
    for name, oid in links:
        target = os.fsdecode(env.local_git(store, 'cat-file', 'blob', oid))
        if not direct_file_link(name, target, files, directories):
            return 'unsupported symlink target: ' + name


def direct_file_link(name, target, files, directories):
    # Validate every intermediate component before allowing ".." to erase it.
    parts = name.split('/')[:-1]
    if target.startswith('/'):
        return False
    *parents, leaf = target.split('/')
    for part in parents:
        if part in ('', '.'):
            continue
        if part == '..':
            if not parts:
                return False
            parts.pop()
        else:
            parts.append(part)
            if '/'.join(parts) not in directories:
                return False
    return '/'.join([*parts, leaf]) in files


def run_check(store, tree, rows, checks):
    """Materialize the validated tree. The caller must authorize the command separately."""
    root = Path(store).parent
    work = root/'candidate'
    work.mkdir()
    env.local_git(store,'read-tree',tree)
    env.local_git(store,'--work-tree='+str(work),'checkout-index','--all')
    home = root/'home'
    home.mkdir()
    if not unchanged(rows,work,tree):
        return dict(status='unverified',reason='checkout differs from merged tree')
    outcomes = []
    for step in checks:
        outcome = execute_check(home,work,step['argv'])
        outcomes.append(outcome)
        if not unchanged(rows,work,tree):
            outcome.update(status='unverified',reason='tracked files changed during validation')
        if outcome['status']!='passed':
            return dict(status=outcome['status'],outcomes=outcomes)
    return dict(status='passed',outcomes=outcomes)


def unchanged(rows,work,tree):
    # Reject collisions and checkout conversions that change the tested bytes.
    algorithm = 'sha1' if len(tree)==40 else 'sha256'
    for row in rows:
        header,name = row.split('\t',1)
        mode,_,oid = header.split()
        file = work/name
        if mode == '120000':
            if file.parent.resolve()!=file.parent or not file.is_symlink():
                return False
            target = os.fsencode(os.readlink(file))
            blob = f'blob {len(target)}\0'.encode() + target
            if hashlib.new(algorithm, blob).hexdigest()!=oid:
                return False
            continue
        if file.is_symlink() or not file.is_file() or file.resolve()!=file:
            return False
        size = file.stat().st_size
        digest = hashlib.new(algorithm, f'blob {size}\0'.encode())
        with file.open('rb') as stream:
            for chunk in iter(lambda: stream.read(65536), b''):
                digest.update(chunk)
        if digest.hexdigest()!=oid or bool(file.stat().st_mode & 0o111)!=(mode=='100755'):
            return False
    return True


def execute_check(home, work, command):
    try:
        with subprocess.Popen(command,cwd=work,env=dict(env.ENV,HOME=str(home),TMPDIR=str(home)),
                              stdin=subprocess.DEVNULL,stdout=sys.stderr,start_new_session=True) as proc:
            try:
                code = proc.wait(timeout=600)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid,signal.SIGKILL)
                return dict(status='unverified',reason='command timed out')
    except OSError as error:
        return dict(status='unverified',reason=error.strerror)
    return dict(status='passed' if code==0 else 'failed',exit_code=code)


def compatibility(meta, checks=None):
    """Use a disposable bare object store. Never run repository merge drivers."""
    pair = {k:meta[k] for k in ('base','head','target')}
    pair['minimum'] = minimum(meta)
    def unknown(reason):
        return dict(pair,status='unverified',reason=reason)
    ancestor = meta['base'] in (meta['head'],meta['target'])
    if ancestor:
        tip = meta['target'] if meta['base']==meta['head'] else meta['head']
        tree = git('rev-parse',tip+'^{tree}').decode().strip()
    if ancestor and checks is None:
        return dict(pair,status='clean',paths=[],tree=tree)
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
        with tempfile.TemporaryDirectory(dir=parent,prefix='delivery-merge-') as root:
            temp = Path(root)/'objects.git'
            temp.mkdir()
            env.local_git(temp,'init','--bare','--template=','--object-format='+algo)
            (Path(temp)/'objects/info/alternates').write_bytes(os.fsencode(objects)+b'\n')
            if not ancestor:
                result = subprocess.run([env.GIT,'--no-replace-objects','merge-tree','--write-tree',
                                         '--name-only','--no-messages','-z',meta['target'],meta['head']],
                                        cwd=temp,env=dict(env.ENV,GIT_ATTR_NOSYSTEM='1'),
                                        capture_output=True,timeout=60)
                if result.returncode not in (0,1):
                    return unknown('isolated merge-tree unavailable or missing objects')
                fields = paths(result.stdout)
                if not fields or not re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}',fields[0]):
                    return unknown('unexpected merge-tree output')
                if result.returncode:
                    return dict(pair,status='conflict',paths=fields[1:])
                tree = fields[0]
            # An empty plan or a report recheck still needs a supported tree.
            if checks is not None:
                rows = paths(env.local_git(temp,'ls-tree','-rz',tree))
                reason = unsupported_entry(temp, rows)
                if reason:
                    return dict(pair,tree=tree,status='unverified',reason=reason)
                if checks:
                    return dict(pair,tree=tree,**run_check(temp,tree,rows,checks))
            return dict(pair,status='clean',paths=[],tree=tree)
    except (OSError,subprocess.SubprocessError):
        return unknown('isolated Git check failed or timed out')


COMPAT_EXIT = {'clean':0,'conflict':1,'unverified':2,'passed':0,'failed':1}


def checked_compatibility(args, meta, plan=None, previous=None):
    checks = validate_plan(plan) if plan is not None else None
    result = compatibility(meta, [] if previous is not None else checks)
    current = identity(args)
    require(all(meta[k]==v for k,v in current.items()), 'candidate changed during compatibility check')
    if previous is not None:
        return compare(result,plan,meta,previous)
    return report(result,plan,meta) if plan is not None else result
