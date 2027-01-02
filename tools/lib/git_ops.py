import os
import subprocess

import environment as env


def git(*args):
    return env.local_git('.', '-c', 'core.fsmonitor=false', '--literal-pathspecs', *args)


def current_branch():
    try:
        ref = os.fsdecode(git('symbolic-ref', '-q', 'HEAD').removesuffix(b'\n'))
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return None
        raise
    if not ref.startswith('refs/heads/'):
        raise ValueError('expected a local branch')
    return ref.removeprefix('refs/heads/')


def commit(ref):
    return git('rev-parse', '--verify', '--end-of-options', ref+'^{commit}').decode().strip()


def paths(raw):
    return [os.fsdecode(p) for p in raw.split(b'\0') if p]
