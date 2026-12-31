import os
import re
from pathlib import Path
import subprocess
import tempfile

import environment as env
from lib.validation import require
from lib.git_ops import git, paths
from lib.review.inventory import content, identity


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
